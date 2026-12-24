"""The record ladder: the stored record formations of the stages ahead, played with today's account (OPT-66).

    .venv/bin/python -m tools.ladder plan --acct NAME [--ahead N | --all] [--lines L[,L]] [--stage ID ...]
    .venv/bin/python -m tools.ladder run --acct NAME [the same scope] [--rerun] [--history off]
    .venv/bin/python -m tools.ladder report --acct NAME [--verbose]
    .venv/bin/python -m tools.ladder check --acct NAME

Why: a saved verdict is stale once the account has grown, and a fresh one costs formations x seeds battles a stage (30) when it only copies, against about 3,000 for a
search.

What plays: the hosted engine (Lua, the game's own) through `tools.lineup._play`, exactly as `tools.records
transfer` plays a stored formation: `records._setup` builds the account, `World.stage` the template team, the
squares, the `BtData` and the seeds of a stage, `records.fit` puts a formation's units on this account's squares.
The differences are the ladder's own and change no battle rule:

- one stage is one task of a `ProcessPoolExecutor` (a new runtime per stage, as `transfer` starts one per stage);
- a battle's time is read by wrapping `lineup._W["host"]` (`TimedHost`): `lineup._play` returns no time (READ IN
  CODE tools/lineup.py `_play`, which calls `_W["host"].run`), and `ms` is the engine's `rounds[].battleMs` summed,
  as gamelab/sim/optimize.py reads it;
- the account is the newest login's and nothing else: a hired hero whose hire has expired
  (`tools.accounts.expired_hires`) is not owned, so a formation that fields one is `expired_hire` and is not played;
  a played row names the active hired heroes it fields (`hired`) and the second the first of their hires ends
  (`hire_ends`), so a reader with a clock can say that a pick's hire has ended since the run;
- a formation plays the record's own artifact when the account owns it, at the account's level, else the
  template's (`artifact_for`). ASSUMED: the client's "use this formation" copies the artifact.
  ASSUMED: an active hired hero can be fielded on a stage (the client's expiry check names no mode, READ IN CODE
  tools/accounts.py, the comment above HIRE_DAY_SECONDS).

The stage file a later step writes (`WORK/ladder/<acct>/stages/<Stage ID>.json`) and its rows are defined in
`gamelab/ladder.py`; `stage_task` returns each formation's facts with that file's row keys and `_play_stage` the
battles with its battle keys.

`check` answers the one question the design rests on: does the pooled play with the wrapped host play what
`tools.records transfer` plays? It takes the stage at the position of the first line in progress, plays its stored
formations twice with the template's artifact (through `play_stages`, and in this process through
`records.play_formations` after `lineup._init`, as `transfer` does) and prints

    pool = in-process: A of B formations; timed battles: C of D
    formations winning every test battle: E of B

A counts the formations whose wins and summed damage are equal in both, C the battles with a result whose `ms` is
above 0 and within 1,000 of `battleSecs * 1000`. It never opens a history run. Exit codes: 0 when A = B, C = D and
B > 0; 1 otherwise, and for no login, template, pack, key, line in progress or stored formation (the reason on
stderr); 2 usage. Printed output holds counts and line-relative stage numbers only: no uid, hero id, artifact id or
Stage ID. The engine prints its own lines to stdout while this process plays (run it through `scripts/q.py --keep`).

`plan`, `run` and `report` are the ladder itself. The scope is the next `--ahead N` stages (default 30) of each line
in progress from its position, cut at the line's last stage or the phase cap as `tools.frontier` cuts its horizon
(`frontier.line_stage_ids` with the cap `frontier.build_report` reads); `--all` goes to that end, `--lines` names
the lines by their stage line number (a line that is not in progress starts at its first stage), `--stage` names
Stage IDs whatever the position.

- `plan` plays and writes nothing. Per line `<kind>: at stage p; stages in scope: a; with stored formations: b of a`,
  then `formations: F (ok f; <other cases>)` and `saved with today's inputs: s of a (of an earlier login: k); to play:
  t stages, at most B battles (W workers)`; k counts the saved stages whose file names an earlier login than
  today's. A stage is saved when its file is fresh (`gamelab.ladder.is_fresh`: the same account state, pack,
  engine, code, ults, buff, seeds, stored formations (`forms_digest`: what decides the battles, not the copy counts),
  the same `played` (`played_digest`: the battle data, and the records of the heroes and the level of the artifact
  its played formations field) and the same expired hires among the heroes its stored formations field), and none of
  its battles had a host error: a file with one is played again. So a hire that runs out, or is renewed, with no new
  login makes the stages that field that hero stale and no other, and so does a hero that was upgraded.
- `run` plays the stages that are not saved (`--rerun`: all of them), one stage a pool task, every formation that
  fits on every seed (no stop rule), and writes one file a stage as each finishes: `<ladder folder>/<acct>/stages/
  <Stage ID>.json` (`gamelab.ladder.stage_doc`, checked with `check_doc`, written beside and moved into place, so an
  interrupted run leaves whole files only). The ladder folder is `ladder/` of the main work folder, or `--out-dir`.
  A stage with stored formations of which none fits gets a file with status `unplayed`; a stage with none stored
  gets no file. A saved stage in scope is updated without play: its file gets today's `login_ms`, the position and
  the saved search's verdict and nothing else (`updates`), because every battle input is equal; a file of a
  later login than this run's is left as it is; when that changed a
  file the run prints `updated without play: u files (login, position or saved verdict)`. The battles
  go to the history store as one run of the tool `ladder` with source and site `transfer`, unless `--history off`. It
  ends with the report's lines and `played: t stages, B battles in M:SS`.
- `report` reads the account's stage files and nothing else (no game load, no store); a file that fails `check_doc`
  is counted in `unreadable files: k` and left out. Its picks line counts the picks whose hire has ended since the
  run, by this computer's clock (`run` ends with the same lines, by the clock of `--when`).

Exit codes of the three: 0 done; 1 no login, template, pack, key or record store (the reason on stderr); 2 usage
(also a stage line or a Stage ID the game files do not hold, and a ladder folder inside the repository); 3 a battle
had a host error or a stage failed (the other files are written; the `played:` line counts both); 130 interrupted.
The workers send the engine's own lines to /dev/null and this process plays no battle, so the last lines of `run`
are the report.
"""
import argparse
import contextlib
import hashlib
import json
import os
import sqlite3
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple
from urllib.parse import quote

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import ladder as gl  # noqa: E402
from gamelab.paths import InsideRepoError, ensure_outside_repo, work_dir  # noqa: E402
from tools import accounts, frontier, history, lineup, records, run_cost  # noqa: E402

AHEAD = 30  # the stages of each line a plan or run takes from its position when no scope is named
CHECK_WORKERS = 2  # `check` plays one stage: the pool is there to be compared, not to be fast
TIME_SLACK_MS = 1000  # `battleSecs` is whole seconds: a battle's `ms` is within this of `battleSecs * 1000`
_POOL = {}  # a pool worker's (work, roster, ults, log), set by `_worker_init`


class Account(NamedTuple):
    """What `context` returns, in the order the plan names: frontier's context dict, the `records.World`, the hero
    ids whose hire has expired (sorted), the hero ids hired and still active (sorted), {artifact id: level} of the
    login, the template's artifact id (None with no stage in scope or a template without one) and {hero id: the
    second its hire ends} of the active hires (`hire_ends`)."""
    ctx: dict
    world: object
    expired: list
    hired: list
    levels: dict
    template: object
    ends: dict


# ---- the account -----------------------------------------------------------------------------------------------

def position_stage(ctx):
    """The Stage ID at the position of the first line in progress (`frontier.classify_lines`,
    `frontier.line_position`) with its catalog row, or (None, None) when no line is in progress."""
    live, _, _ = frontier.classify_lines(ctx["progress"], ctx["catalog"], ctx["phase"])
    if not live:
        return None, None
    row, cur, point = live[0]
    return frontier.line_position(row, cur, point)[0], row


def stage_row(world, stage):
    """(group, the stage's `records.stage_map` row) of a Stage ID, or (None, None) when the map lacks it."""
    for group, rows in world.smap.items():
        for r in rows:
            if r[0] == stage:
                return group, r
    return None, None


def template_artifact(tpl):
    """The artifact id of a team template (`World.stage(...)["tpl"]`): the first `fairyID` of the template's own
    team, as tools/lineup.py `_main` reads `tpl_art`; None when it has none."""
    ids = [f["fairyID"] for f in (tpl.get("self") or {}).get("fairies") or []]
    return ids[0] if ids else None


def clock(ctx=None):
    """The clock in seconds: the context's `now` (`--when`, as `frontier.load_context` read it), else this
    computer's."""
    return int((ctx or {}).get("now") or time.time())


def hire_ends(user, days):
    """{hero id: the second its hire ends} of `user.voidRent.heroes`: the `ts` of the hero's last record + `days` *
    86400, the rule of `tools.accounts.expired_hires` (the last record of a hero decides; the hire has ended when
    that second is below the clock). {} when `days` is None: the length is unknown and every hire counts as
    expired."""
    if days is None:
        return {}
    last = {}
    for r in getattr(getattr(user, "voidRent", None), "heroes", ()):
        last[int(r.heroID)] = r
    return {h: int(r.ts) + days * accounts.HIRE_DAY_SECONDS for h, r in last.items()}


def context(args, first=lambda ctx: position_stage(ctx)[0]):
    """Read the account once for the position (`frontier.load_context`: the hot-update pack, the newest login) and
    once for the battles (`records._setup`, given the same capture folders), and stop with exit 1 when the two reads
    are not one account: the uid, the account state or the login time of the first stage in scope (`first(ctx)`, a
    Stage ID or None) differ from `ctx["today"]`. Hired heroes whose hire has expired leave `World.owned`. Returns an
    `Account`. Exits 1 with the reason on stderr for no pack, key, captures, login or template."""
    ctx = frontier.load_context(args, lambda m: print(m, file=sys.stderr))
    if ctx is None:
        sys.exit(1)
    args.captures = ctx["dirs"]
    world = records._setup(args)
    template = None
    stage = first(ctx)
    row = stage_row(world, stage)[1] if stage is not None else None
    if row is not None:
        prep = world.stage(row, [])
        meta, today = prep["meta"](), ctx["today"]
        differ = [what for what, a, b in (("uid", meta.get("uid"), today["uid"]),
                                          ("account state", meta.get("account_state"), today["state"]),
                                          ("login time", meta.get("login_ms"), today["login_ms"])) if a != b]
        if differ:
            print(f"ladder: the position and the battles read two accounts ({', '.join(differ)} differ): the same "
                  "capture folders gave another login", file=sys.stderr)
            sys.exit(1)
        template = template_artifact(prep["tpl"])
    user = ctx["acc"]["user"]
    rented = {int(r.heroID) for r in getattr(getattr(user, "voidRent", None), "heroes", ())}
    days = accounts.hire_days(ctx["lua"])
    expired = sorted(set(accounts.expired_hires(user, clock(ctx), days)))
    for h in expired:
        world.owned.pop(h, None)
    ends = {h: end for h, end in hire_ends(user, days).items() if h not in expired}
    # the account's artifact levels, as tools/lineup.py `_main` builds `owned` before `artifact_candidates`
    levels = {f.tid: f.level for f in user.fairies}
    return Account(ctx, world, expired, sorted(rented - set(expired)), levels, template, ends)


# ---- the stored formations -------------------------------------------------------------------------------------

def store_rows(groups):
    """The stored formations of `groups` (`records.formations` rows) as dicts {"id", "source", "group", "teams",
    "units", "copy_wins", "copy_tries", "control", "artifact"}, in `formations` order: the counts and `control` are
    the list entry's (`lineups`, None for a formation that is only a record), the artifact the record's
    (`records.artifact_id`) and else the list entry's. The history store is opened read-only, as
    tools/lineup_seeds.py `load_formations` opens it: nothing is created. No store, no group or a store without the
    record tables: []."""
    groups = list(groups)
    if not groups:
        return []
    db = history.history_dir(cli=True) / "battles.db"
    if not db.is_file():
        return []
    con = sqlite3.connect(f"file:{quote(str(db))}?mode=ro", uri=True, timeout=60)
    try:
        forms = records.formations(SimpleNamespace(db=con), groups)
        lists = {r[0]: r[1:] for r in con.execute(
            "SELECT bt_id, win_count, total_count, control, artifact_id FROM lineups")}
        recs = dict(con.execute("SELECT record_id, artifact_id FROM records"))
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return []
        raise
    finally:
        con.close()
    out = []
    for bt_id, src, grp, teams, units in forms:
        wins, tries, control, art = lists.get(bt_id, (None, None, None, None))
        out.append({"id": bt_id, "source": src, "group": grp, "teams": teams, "units": units, "copy_wins": wins,
                    "copy_tries": tries, "control": control, "artifact": recs.get(bt_id) or art})
    return out


def as_forms(rows):
    """`store_rows` rows as the `records.formations` tuples `World.stage` and `records.play_formations` take."""
    return [(r["id"], r["source"], r["group"], r["teams"], r["units"]) for r in rows]


def artifact_for(record_artifact, owned_levels, template_artifact):
    """(play, id, level, "record" | "template") for a formation: the record's own artifact when the account owns it,
    at the account's level, else the template's. `play` is what `lineup._play` takes: None when the id is the
    template's (no swap is sent, so the battle is the one `tools.records transfer` plays), else (id, level)."""
    if record_artifact and record_artifact in owned_levels:
        art, src = record_artifact, "record"
    else:
        art, src = template_artifact, "template"
    level = owned_levels.get(art)
    return (None if art == template_artifact else (art, level)), art, level, src


def copied_exactly(units, tpl, team, pets, res, artifact_from):
    """Whether an `ok` fit `res` (`records.fit`) of the stored `units` plays exactly what the record gives: no unit
    moved, the record's own artifact, no unit `invented` (a played extra unit or pet whose square the record did not
    give: `fit` puts it on the lowest free square and does not count it in `moved`) and none `dropped` (a stored unit
    that is not played: an extra unit the template lacks, a second one of the same hero and id, a pet or a pet's
    second unit the team has no place for)."""
    given = {(u[3], u[1]) for u in units if u[0] == "sub" and u[3] is not None}
    invented = sum((h, x["unitKey"]["subordinate"]["tid"]) not in given for h, x in lineup.sub_units(tpl, team))
    invented += bool(pets) and not any(u[0] == "pet" for u in units)
    invented += len(pets) > 1 and not any(u[0] == "sub" and u[3] is None for u in units)
    dropped = len(units) - (len(res["slots"]) - invented)
    return res["moved"] == 0 and invented == 0 and dropped == 0 and artifact_from == "record"


def stage_task(world, row, group, rows, expired, hired=(), levels=None, template=None, prep=None, ends=None):
    """(task, facts) of one stage. `row` is the stage's `records.stage_map` row, `rows` its formations (`store_rows`)
    in the order they are to play, `expired` and `hired` the hero ids of `context`, `levels` and `template` the
    account's artifact levels and the template's artifact (`levels` empty: every formation plays the template's).
    `prep` is `world.stage(row, forms)` of these formations when the caller has it already, `ends` the account's
    {hero id: the second its hire ends} (`Account.ends`; None: no end is known).

    A formation of more than one team is `multi_team`, one that fields a hero of `expired` is `expired_hire`, the
    others get `records.fit`'s case; only `ok` plays. `task` is picklable: {"stage", "group", "rule", "data" (the
    `BtData` bytes), "tpl" (the template team), "seeds", "formations": [{"id", "team", "slots", "play"}]}. `facts`
    is one dict per formation, in `rows` order, with the keys of a `formations` row of the stage file
    (gamelab/ladder.py) but the score: "id", "source", "case", "copy_wins", "copy_tries", "control", and for an `ok`
    one "team", "squares" (the heroes' squares, then those of their extra units, `lineup.sub_units`), "pet_squares"
    (0, 1 or 2), "artifact", "artifact_level", "artifact_from", "moved", "ignored_subs", "exact" (nothing moved,
    every stored unit played, every played unit on a square the record gave, and the record's own artifact:
    `copied_exactly`), "hired" (the active hired heroes it fields) and "hire_ends" (the
    earliest end in `ends` among those; None when it fields none or no end is known)."""
    stage, rule = row[0], row[1]
    if prep is None:
        prep = world.stage(row, as_forms(rows))
    tpl, pets_of = prep["tpl"], prep.get("pets_of")
    gone, lent, levels, ends = set(expired), set(hired), levels or {}, ends or {}
    todo, facts = [], []
    for r in rows:
        units, pets = r["units"], ()
        heroes = [u[1] for u in units if u[0] == "hero"]
        if r["teams"] != 1:
            res = records._fail("multi_team")
        elif any(h in gone for h in heroes):
            res = records._fail("expired_hire")
        else:
            pets = records._pets(units, world.owned, pets_of)
            res = records.fit(units, tpl, prep["free"], prep["cells"], world.owned, pets)
        fact = {"id": r["id"], "source": r["source"], "case": res["case"], "copy_wins": r["copy_wins"],
                "copy_tries": r["copy_tries"], "control": r["control"]}
        if res["case"] == "ok":
            team, slots = res["team"], res["slots"]
            n = len(lineup.team_units(tpl, team))  # the heroes, then the extra units of `lineup.sub_units`
            play, art, level, src = artifact_for(r["artifact"], levels, template)
            mine = sorted(h for h in team if h in lent)
            fact.update(team=list(team), squares=list(slots[:n]), pet_squares=list(slots[n:]), artifact=art,
                        artifact_level=level, artifact_from=src, moved=res["moved"],
                        ignored_subs=res["ignored_subs"],
                        exact=copied_exactly(units, tpl, team, pets, res, src),
                        hired=mine, hire_ends=min((ends[h] for h in mine if h in ends), default=None))
            todo.append({"id": r["id"], "team": tuple(team), "slots": tuple(slots), "play": play})
        facts.append(fact)
    task = {"stage": stage, "group": group, "rule": rule, "data": prep["data"], "tpl": tpl,
            "seeds": list(prep["seeds"]), "formations": todo}
    return task, facts


# ---- the workers -----------------------------------------------------------------------------------------------

def _worker_init(work, roster, ults, log):
    """The pool's initializer: keep what every `lineup._init` of this worker needs, and send fd 1 to /dev/null
    unless GAMELAB_ENGINE_STDOUT is set (the game's Lua prints about 200 lines a battle; the lines of
    `lineup._init_worker`, which cannot be called here because it also calls `_init`)."""
    _POOL.update(work=work, roster=roster, ults=ults, log=log)
    if not os.environ.get("GAMELAB_ENGINE_STDOUT"):
        try:
            sys.stdout.flush()
        except Exception:
            pass
        fd = os.open(os.devnull, os.O_WRONLY)
        os.dup2(fd, 1)
        os.close(fd)


class TimedHost:
    """A stand-in for `lineup._W["host"]`: `run` keeps the battle's output in `out` (None while it runs and after a
    host error) and every other attribute is the host's (`lua_shape`, `new_runtime`, `load`, ...)."""

    def __init__(self, host):
        self._host = host
        self.out = None

    def run(self, lua, msg, **kw):
        self.out = None
        self.out = self._host.run(lua, msg, **kw)
        return self.out

    def __getattr__(self, name):
        return getattr(self._host, name)


def _whole(x):
    """`x` as an int when it is a whole number (a Lua float that holds one), else as given."""
    return int(x) if isinstance(x, float) and x.is_integer() else x


def battle_row(seed, played, out):
    """One battle of the stage file: {"seed", "result", "damage", "ms", "secs"} from `lineup._play`'s tuple and the
    host's output of that battle. `ms` is the engine's `rounds[].battleMs` summed and `secs` its `battleSecs`; both
    are None when the host failed (result None) or left no output."""
    result, damage = played[3], played[4]
    if result is None or out is None:
        return {"seed": seed, "result": result, "damage": damage, "ms": None, "secs": None}
    ms = sum(r.get("battleMs") or 0 for r in out.get("rounds") or ())
    return {"seed": seed, "result": result, "damage": damage, "ms": _whole(ms), "secs": _whole(out.get("battleSecs"))}


def _play_stage(task):
    """Play one `stage_task` task in this process: a new runtime (`lineup._init`), the host wrapped for the time,
    each formation in the task's order on every seed inside the task's `site` (default `transfer`), with the open
    history spool's `record_id` set to the formation's id. Returns (stage, {id: [battle rows]}). A host error is a
    battle with result None and does not stop the stage; the spool is closed whatever happens."""
    out = {}
    try:
        lineup._init(_POOL["work"], task["data"], task["tpl"], _POOL["roster"], _POOL["ults"], _POOL["log"])
        timed = lineup._W["host"] = TimedHost(lineup._W["host"])
        for f in task["formations"]:
            log = lineup._W.get("log")
            if log is not None:
                log.record_id = f["id"]
            battles = out[f["id"]] = []
            with lineup._site(task.get("site", "transfer")):
                for seed in task["seeds"]:
                    timed.out = None  # a battle that fails before the host runs must not read the last one's time
                    played = lineup._play((task["stage"], task["group"], task["rule"], f["team"], seed, f["play"],
                                           f["slots"]))
                    battles.append(battle_row(seed, played, timed.out))
    finally:
        lineup._close_log()
    return task["stage"], out


def play_stages(tasks, workers, init):
    """Play `stage_task` tasks, one stage a task of a `ProcessPoolExecutor(workers)` whose workers start with
    `_worker_init(*init)` (`init`: work folder, roster, ults, history log arguments or None). Yields (stage,
    {id: [battle rows]}, None) as stages finish, or (stage, None, the error's text) for a stage whose worker raised.
    A task with no formation yields (stage, {}, None) first and is not sent to the pool; with none to send no pool
    starts. One progress line to stderr per finished stage, with the count only."""
    tasks = list(tasks)
    todo = [t for t in tasks if t["formations"]]
    for t in tasks:
        if not t["formations"]:
            yield t["stage"], {}, None
    if not todo:
        return
    ex = ProcessPoolExecutor(workers, initializer=_worker_init, initargs=tuple(init))
    try:
        futures = {ex.submit(_play_stage, t): t["stage"] for t in todo}
        for done, fut in enumerate(as_completed(futures), 1):
            try:
                stage, battles = fut.result()
                err = None
            except Exception as e:  # noqa: BLE001 - a failed stage is reported; the other stages go on
                stage, battles, err = futures[fut], None, f"{type(e).__name__}: {e}"[:500]
            print(f"ladder: {done} of {len(todo)} stages played", file=sys.stderr)
            yield stage, battles, err
    finally:
        ex.shutdown(wait=True, cancel_futures=True)


# ---- check -----------------------------------------------------------------------------------------------------

def timed_ok(b):
    """True for a battle with a result whose `ms` is above 0 and within `TIME_SLACK_MS` of `secs * 1000`."""
    return (b["result"] is not None and b["ms"] is not None and b["secs"] is not None and b["ms"] > 0
            and abs(b["ms"] - b["secs"] * 1000) <= TIME_SLACK_MS)


def compare(pooled, direct, n_seeds):
    """The counts of `check`: {"equal", "formations", "timed", "battles", "every"}. `pooled` is {id: [battle rows]} of
    `play_stages`, `direct` {id: (wins, summed damage)} of the formations `records.play_formations` played.
    "formations" counts the ids either side played, "equal" those both played with equal wins and summed damage."""
    ids = sorted(set(pooled) | set(direct), key=str)
    equal = sum(1 for i in ids if i in pooled and i in direct and direct[i] == (
        sum(b["result"] == 1 for b in pooled[i]), sum(b["damage"] or 0 for b in pooled[i])))
    battles = [b for bs in pooled.values() for b in bs]
    return {"equal": equal, "formations": len(ids), "timed": sum(timed_ok(b) for b in battles),
            "battles": len(battles),
            "every": sum(1 for bs in pooled.values() if bs and sum(b["result"] == 1 for b in bs) == n_seeds)}


def cmd_check(args):
    args.history = "off"  # a check is not a result: no history run is opened and no battle is logged
    acc = context(args)
    stage, line = position_stage(acc.ctx)
    if stage is None:
        print("ladder check: no line in progress in the newest login", file=sys.stderr)
        return 1
    world = acc.world
    group, row = stage_row(world, stage)
    number = stage - line["first"] + 1
    if row is None or not records.single_field(world.smap.get(group)):
        print(f"ladder check: stage {number} of the line {line['kind']} is not a single-field stage of the Stage "
              "config", file=sys.stderr)
        return 1
    rows = store_rows([group])
    if not rows:
        print(f"ladder check: no stored formation for stage {number} of the line {line['kind']} "
              "(python -m tools.records harvest, tools.fetch_records)", file=sys.stderr)
        return 1
    # `levels` empty: the template's artifact for every formation, which is what `transfer` plays
    task, facts = stage_task(world, row, group, rows, acc.expired, acc.hired, {}, acc.template)
    cases = {}
    for f in facts:
        cases[f["case"]] = cases.get(f["case"], 0) + 1
    work = str(work_dir())
    pooled = {}
    for _, battles, err in play_stages([task], CHECK_WORKERS, (work, world.roster, world.ults, None)):
        if err is not None:
            # the error's text may quote an id: its type is printed
            print(f"ladder check: the pooled stage failed: {err.split(':')[0]}", file=sys.stderr)
            return 1
        pooled = battles
    forms = [(r["id"], r["source"], r["group"], r["teams"], r["units"]) for r in rows]
    prep = world.stage(row, forms)
    try:
        lineup._init(work, prep["data"], prep["tpl"], world.roster, world.ults, None)
        res = records.play_formations(stage, group, row[1], forms, prep["tpl"], prep["free"], prep["cells"],
                                      world.owned, prep["seeds"], pets_of=prep.get("pets_of"))
    finally:
        lineup._close_log()
    direct = {bt_id: (wins, dmg) for bt_id, _, r, wins, _, dmg in res if r["case"] == "ok"}
    c = compare(pooled, direct, len(prep["seeds"]))
    sys.stdout.flush()
    print(f"stage {number} of the line {line['kind']}: stored formations {len(rows)} ("
          + "; ".join(f"{k} {v}" for k, v in sorted(cases.items())) + f"), {len(prep['seeds'])} seeds")
    print(f"pool = in-process: {c['equal']} of {c['formations']} formations; "
          f"timed battles: {c['timed']} of {c['battles']}")
    print(f"formations winning every test battle: {c['every']} of {c['formations']}")
    ok = c["formations"] > 0 and c["equal"] == c["formations"] and c["timed"] == c["battles"]
    return 0 if ok else 1


# ---- which stages ----------------------------------------------------------------------------------------------

class UsageError(Exception):
    """A scope the game files do not hold (a stage line, a Stage ID): exit 2, known only after the game has loaded."""


class Line(NamedTuple):
    """One line of the scope: its catalog row, the Stage ID of its position (the line's first stage when it is not
    in progress), the Stage IDs in scope in order, and whether the line is in progress."""
    row: dict
    position: int
    stages: list
    live: bool


def _lines_of(ctx):
    """({line: its catalog row} of the lines that have stages, {line: (row, cur, point)} of the lines in progress)."""
    live = frontier.classify_lines(ctx["progress"], ctx["catalog"], ctx["phase"])[0]
    return ({r["line"]: r for r in ctx["catalog"]["lines"] if r["first"] is not None},
            {row["line"]: (row, cur, point) for row, cur, point in live})


def _line(ctx, row, live, stages=None, ahead=None):
    """The `Line` of a catalog row. Without `stages`: the next `ahead` stages from the position (None: to the end),
    cut at the line's last stage or the phase cap by `frontier.line_stage_ids`, with the cap `frontier.build_report`
    hands to `line_view`. A line that is not in progress stands at its first stage."""
    _, cur, point = live.get(row["line"], (row, row["first"], 0))
    if stages is None:
        horizon = row["last"] - row["first"] + 1 if ahead is None else ahead
        stages = frontier.line_stage_ids(row, cur, point, horizon, row["caps"].get(ctx["phase"]))
    return Line(row, frontier.line_position(row, cur, point)[0], list(stages), row["line"] in live)


def line_scope(ctx, ahead, lines=None):
    """[Line] of the lines in progress, or of the stage line numbers `lines` (in the catalog's order). `ahead` None
    is `--all`. UsageError for a number the season's catalog has no line with stages for."""
    rows, live = _lines_of(ctx)
    unknown = [n for n in lines or () if n not in rows]
    if unknown:
        raise UsageError(f"--lines: no stage line {', '.join(map(str, unknown))} with stages in season "
                         f"{ctx['catalog'].get('season')} (python -m tools.stage_lines lists them)")
    return [_line(ctx, rows[n], live, ahead=ahead) for n in sorted(live if lines is None else lines)]


def stage_scope(ctx, world, stages):
    """[Line] for explicit Stage IDs, whatever the position: one `Line` per line that holds any, with those stages.
    UsageError (naming the place on the command line, not the id) for an id the Stage config lacks or whose line
    is not in the season's catalog."""
    rows, live = _lines_of(ctx)
    where = {r[0]: r for group_rows in world.smap.values() for r in group_rows}
    by_line = {}
    for i, stage in enumerate(stages, 1):
        r = where.get(stage)
        if r is None:
            raise UsageError(f"--stage: value {i} is not a Stage ID of the Stage config")
        if r[2] not in rows:
            raise UsageError(f"--stage: value {i} is on no stage line of season {ctx['catalog'].get('season')}")
        by_line.setdefault(r[2], set()).add(stage)
    return [_line(ctx, rows[n], live, stages=sorted(ids)) for n, ids in sorted(by_line.items())]


# ---- the stage files -------------------------------------------------------------------------------------------

class Stage(NamedTuple):
    """One stage in scope. `facts` are its formations' facts in play order ([]: none stored, so no file); `inputs`
    the stage file's `inputs` but `played_at`; `task` the pool task, None when nothing of it is to play (no
    formation fits, or the stage is saved and not replayed); `battles` the battles a play of it takes; `fresh`
    whether its file is saved from these inputs; `meta` builds the history run's metadata; `kept` the file's checked
    doc when it is fresh, else None."""
    stage: int
    line: int
    kind: str
    number: int
    position: int
    group: object
    rule: object
    facts: list
    inputs: object
    task: object
    battles: int
    fresh: bool
    meta: object
    kept: object


def stage_dir(args):
    """`<ladder folder>/<acct>/stages`, the ladder folder being `--out-dir` or `ladder/` of the main work folder
    (`tools.capture_coverage.main_work`). InsideRepoError inside the repository. Creates nothing."""
    from tools import capture_coverage
    root = Path(args.out_dir) if args.out_dir else capture_coverage.main_work() / "ladder"
    return ensure_outside_repo(root) / args.acct / "stages"


def forms_digest(rows):
    """16 hex digits over a stage's stored formations (`store_rows` rows, in any order): the stage file's `forms`.
    Per formation only what decides its battles counts: its id, source, teams, units and artifact id. The copy
    counts and `control` are left out: the server keeps counting, so they change with a list fetch while no battle
    input does. The file keeps showing the copy counts of the play."""
    kept = [{k: r[k] for k in ("id", "source", "teams", "units", "artifact")} for r in rows]
    text = json.dumps(sorted(kept, key=lambda r: str(r["id"])), sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def played_digest(task, facts, roster):
    """16 hex digits over exactly what a stage's worker gets and its file shows: the stage file's `played`. It covers
    the battle data and the template team, the rule, the seeds, each played formation's heroes, squares and artifact
    with its level (`task`, None for a stage nothing is built for), the whole hero record of every hero a played
    formation fields (`roster`, {hero id: bytes}) and each row's id, case and fit facts (`gamelab.ladder.FIT_KEYS`).
    The copy counts and `control` are not in it: they are not in `FIT_KEYS`. The formations are hashed in id order,
    because the play order follows the copy rates, which decide no battle. It is per stage
    because `state` covers no hero record, and a digest of the whole roster would make every stage stale
    for one upgraded hero: a hero no played formation of the stage fields leaves the stage fresh. The record is hashed
    whole, so a field that decides no battle counts too: `skinID` and `isPinned` are in it (READ IN CODE the `Hero`
    message of the work folder's msg_msg.proto), and changing one replays every stage that fields the hero (ASSUMED: not
    tested singly). That is the safe side."""
    heroes = sorted({h for f in (task or {}).get("formations", ()) for h in f["team"]})
    body = {"task": None if task is None else {
                "data": hashlib.sha256(task["data"]).hexdigest(), "tpl": task["tpl"], "group": task["group"],
                "rule": task["rule"], "seeds": task["seeds"],
                "formations": sorted(task["formations"], key=lambda f: str(f["id"]))},
            "heroes": [[h, hashlib.sha256(roster[h]).hexdigest() if h in roster else None] for h in heroes],
            "rows": sorted(([str(f["id"]), f["case"]] + [f.get(k) for k in gl.FIT_KEYS] for f in facts),
                           key=lambda r: r[0])}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def read_doc(path):
    """The checked stage file at `path`, or None: no file, not JSON, or not what `gamelab.ladder.check_doc`
    accepts."""
    try:
        with open(path, encoding="utf-8") as f:
            return gl.check_doc(json.load(f))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def read_docs(folder):
    """(the checked stage files of `folder`, how many of its files are unreadable); ([], 0) with no folder."""
    docs, bad = [], 0
    for path in sorted(Path(folder).glob("*.json")) if Path(folder).is_dir() else ():
        doc = read_doc(path)
        if doc is None:
            bad += 1
        else:
            docs.append(doc)
    return docs, bad


def write_doc(path, doc):
    """Write a stage file: checked as it will be read (`check_doc` on the JSON text's own reading), written to a
    temporary file in the same folder and moved into place, so a file is whole or absent. ValueError when the
    check fails; nothing is written then."""
    text = json.dumps(doc, indent=1, sort_keys=True) + "\n"
    gl.check_doc(json.loads(text))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


def saved_verdicts(ctx):
    """{stage: verdict} of the saved search results of the account (`frontier.stage_verdicts` over
    `gamelab.web.data.saved_entries` of `frontier.lineup_dirs()`), read once a run."""
    from gamelab.web.data import saved_entries
    entries = []
    for d in frontier.lineup_dirs():
        entries += saved_entries(d)[0]
    return frontier.stage_verdicts(entries, ctx["uid"], ctx["today"], ctx["buff_for"],
                                   unlabelled=ctx.get("unlabelled"))[0]


def saved_of(verdicts, stage):
    """The stage file's `saved`: the saved search's verdict for the stage and whether it is from today's login."""
    v = verdicts.get(stage)
    if v is None:
        return {"verdict": "none", "fresh": False}
    return {"verdict": "won" if v["won"] else "no winner", "fresh": bool(v["fresh"])}


def gather(acc, scope, args, folder):
    """[Stage] of `scope` in its order: each stage's stored formations in play order (`gamelab.ladder.play_order`),
    fitted (`stage_task`), with the inputs its file is fresh against. A stage of a group that is not single-field
    has every formation `multi_field` and inputs without seeds and buff (nothing is built for it). The inputs'
    `expired` are the account's expired hires that a stored formation of the stage fields: every hero unit of its
    stored units, played or not, whatever its number of teams (the store holds the units of a formation's first
    team only, READ IN CODE tools/records.py `_store_lineup` and `_record_row`; a formation of more teams is never
    played, so its other teams decide no row). The pool task is kept only for a stage that is to play: not saved,
    or `--rerun`."""
    from tools import stage_pngs  # lazy: it imports tools.lineup's heavier parts
    world, today, rerun = acc.world, acc.ctx["today"], getattr(args, "rerun", False)
    where = {r[0]: (group, r) for group, group_rows in world.smap.items() for r in group_rows}
    ids = [s for ln in scope for s in ln.stages]
    stored = {}
    for r in store_rows(sorted({where[s][0] for s in ids if s in where})):
        stored.setdefault(r["group"], []).append(r)
    base = {"acct": args.acct, "uid": today["uid"], "state": today["state"], "login_ms": today["login_ms"],
            "pack_hash": today["pack_hash"], "engine_digest": history.engine_digest(),
            "code_digest": stage_pngs.code_digest(), "ults": args.ults}
    out = []
    for ln in scope:
        first = ln.row["first"]
        for stage in ln.stages:
            group, row = where.get(stage, (None, None))
            rows = gl.play_order(stored.get(group, ()))
            head = (stage, ln.row["line"], ln.row["kind"], stage - first + 1, ln.position - first + 1, group,
                    row[1] if row else None)
            if not rows:
                out.append(Stage(*head, [], None, None, 0, False, None, None))
                continue
            task = meta = None
            if records.single_field(world.smap.get(group)):
                prep = world.stage(row, as_forms(rows))
                task, facts = stage_task(world, row, group, rows, acc.expired, acc.hired, acc.levels, acc.template,
                                         prep=prep, ends=acc.ends)
                meta = prep["meta"]
                seeds, buff = list(prep["seeds"]), list(meta()["buff"])
            else:
                facts = [{"id": r["id"], "source": r["source"], "case": "multi_field", "copy_wins": r["copy_wins"],
                          "copy_tries": r["copy_tries"], "control": r["control"]} for r in rows]
                seeds, buff = [], None
            fielded = {u[1] for r in rows for u in r["units"] if u[0] == "hero"}
            inputs = {**base, "buff": buff, "seeds": seeds, "forms": forms_digest(rows),
                      "played": played_digest(task, facts, world.roster),
                      "expired": sorted(set(acc.expired) & fielded)}
            doc = read_doc(folder / f"{stage}.json")
            fresh = doc is not None and doc["stage"] == stage and gl.is_fresh(doc, inputs)
            battles = len(task["formations"]) * len(seeds) if task else 0
            if not battles or (fresh and not rerun):
                task = None  # the `BtData` of a stage that does not play is not kept
            out.append(Stage(*head, facts, inputs, task, battles, fresh, meta, doc if fresh else None))
    return out


def plan_lines(scope, stages, workers, rerun=False):
    """The lines of `plan`: one per line of the scope, the formations by case, and what a run plays."""
    out, by_line = [], {}
    for s in stages:
        by_line.setdefault(s.line, []).append(s)
    for ln in scope:
        mine = by_line.get(ln.row["line"], [])
        at = f"at stage {ln.position - ln.row['first'] + 1}" + (
            "" if ln.live else " (the line is not in progress: its first stage)")
        out.append(f"{ln.row['kind']}: {at}; stages in scope: {len(mine):,}; with stored formations: "
                   f"{sum(bool(s.facts) for s in mine):,} of {len(mine):,}")
    cases = {}
    for s in stages:
        for f in s.facts:
            cases[f["case"]] = cases.get(f["case"], 0) + 1
    other = "".join(f"; {k} {v:,}" for k, v in sorted(cases.items()) if k != "ok")
    out.append(f"formations: {sum(cases.values()):,} (ok {cases.get('ok', 0):,}{other})")
    play = to_play(stages, rerun)
    earlier = sum(s.kept["inputs"]["login_ms"] < s.inputs["login_ms"] for s in stages if s.kept)
    out.append(f"saved with today's inputs: {sum(s.fresh for s in stages):,} of {len(stages):,} (of an earlier login: "
               f"{earlier:,}); to play: {len(play):,} stages, at most {sum(s.battles for s in play):,} battles "
               f"({workers} workers)")
    return out


def to_write(stages, rerun=False):
    """The stages a run writes a file for: stored formations, and not saved (or `rerun`)."""
    return [s for s in stages if s.facts and (rerun or not s.fresh)]


def to_play(stages, rerun=False):
    """Those of `to_write` with a formation that fits: the stages that play battles."""
    return [s for s in to_write(stages, rerun) if s.battles]


def updates(stages, verdicts, rerun=False):
    """[(stage, doc)] of the fresh files a run changes without play ([] with `rerun`): the kept doc with today's
    login, position and saved verdict, only where that differs from the file. Nothing else of it changes, not
    `played_at` and no row: fresh means every battle input is equal. A file of a later login than this run's (an older
    `--captures` folder, `--account-from none`) is not touched: its login, position and verdict are the newer ones."""
    if rerun:
        return []
    docs = [(s, {**s.kept, "position": s.position, "inputs": {**s.kept["inputs"], "login_ms": s.inputs["login_ms"]},
                 "saved": saved_of(verdicts, s.stage)})
            for s in stages if s.kept and s.kept["inputs"]["login_ms"] <= s.inputs["login_ms"]]
    return [(s, doc) for s, doc in docs if doc != s.kept]


# ---- plan, run, report -----------------------------------------------------------------------------------------

def prepare(args):
    """What `plan` and `run` read: (the `Account`, the scope, its stages, the account's stage folder). Exits 1
    with the reason on stderr for what the game load lacks and for no record store; UsageError and InsideRepoError
    are the caller's exit 2."""
    folder = stage_dir(args)  # refused inside the repository before the game loads
    box = {}

    def first(ctx):
        if args.stage:
            return min(args.stage)
        box["scope"] = line_scope(ctx, None if args.all else args.ahead or AHEAD, args.lines)
        return next((s for ln in box["scope"] for s in ln.stages), None)
    acc = context(args, first)
    if not records._store_exists():
        print("ladder: no record store (python -m tools.records harvest, tools.fetch_records)", file=sys.stderr)
        sys.exit(1)
    scope = stage_scope(acc.ctx, acc.world, args.stage) if args.stage else box["scope"]
    return acc, scope, gather(acc, scope, args, folder), folder


def cmd_plan(args):
    acc, scope, stages, _ = prepare(args)
    sys.stdout.flush()
    print("\n".join(plan_lines(scope, stages, args.workers)))
    return 0


def _report(folder, args, now, verbose=False):
    docs, bad = read_docs(folder)
    print("\n".join(gl.report_lines(docs, verbose, now, acct=args.acct)))
    if bad:
        print(f"unreadable files: {bad:,}")


def cmd_run(args, argv):
    acc, scope, stages, folder = prepare(args)
    write, play = to_write(stages, args.rerun), to_play(stages, args.rerun)
    sys.stdout.flush()
    print("\n".join(plan_lines(scope, stages, args.workers, args.rerun)))
    if not play:
        print("nothing to play")
    verdicts = saved_verdicts(acc.ctx) if write or (not args.rerun and any(s.kept for s in stages)) else {}
    done = battles_played = host_errors = failed = 0
    interrupted = False

    def save(s, build):
        nonlocal failed
        try:
            write_doc(folder / f"{s.stage}.json", build())
        except ValueError as e:  # the message of stage_doc and check_doc names no id
            failed += 1
            print(f"ladder: stage {s.number} of the line {s.kind}: no file written: {e}", file=sys.stderr)
            return False
        return True

    def played(s, battles):
        return lambda: gl.stage_doc(
            s.stage, s.line, s.kind, s.number, s.position, s.group, s.rule,
            {**s.inputs, "played_at": int(time.time())}, s.facts, battles, saved_of(verdicts, s.stage))

    for s in write:
        if not s.battles:
            save(s, played(s, {}))  # stored formations and none that fits: status `unplayed`
    updated = sum(save(s, lambda doc=doc: doc) for s, doc in updates(stages, verdicts, args.rerun))
    if updated:
        print(f"updated without play: {updated:,} files (login, position or saved verdict)")
    start = time.monotonic()
    if play:
        by_stage = {s.stage: s for s in play}
        with run_cost.keep_awake() as sleep:
            print(sleep)
            run = lineup.history_run(args, "ladder", argv, play[0].meta, {s.stage: s.line for s in play})
            pool = play_stages([s.task for s in play], args.workers,
                               (str(work_dir()), acc.world.roster, acc.world.ults,
                                {**run.log, "source": "transfer"} if run else None))
            try:
                for stage, battles, err in pool:
                    s = by_stage[stage]
                    if err is not None:  # the error's text may quote an id: its type is printed
                        failed += 1
                        print(f"ladder: stage {s.number} of the line {s.kind} failed: {err.split(':')[0]}",
                              file=sys.stderr)
                    elif save(s, played(s, battles)):
                        done += 1
                        rows = [b for bs in battles.values() for b in bs]
                        battles_played += len(rows)
                        host_errors += sum(b["result"] is None for b in rows)
            except KeyboardInterrupt:
                interrupted = True
            finally:
                pool.close()  # the workers stop and close their spools before the run is merged
                lineup.history_finish(run)
    sys.stdout.flush()
    _report(folder, args, clock(acc.ctx))
    if play:
        print(f"played: {done:,} stages, {battles_played:,} battles in {run_cost.mmss(time.monotonic() - start)}"
              + (f"; battles with a host error: {host_errors:,}; stages that failed: {failed:,}"
                 if host_errors or failed else ""))
    if interrupted:
        print("ladder: interrupted; the stages played so far are saved and a new run goes on from there",
              file=sys.stderr)
        return 130
    return 3 if host_errors or failed else 0


def cmd_report(args):
    _report(stage_dir(args), args, clock(), args.verbose)
    return 0


# ---- the command line ------------------------------------------------------------------------------------------

def _lines_arg(text):
    out = []
    for part in text.split(","):
        part = part.strip()
        if not part.isdigit():
            raise argparse.ArgumentTypeError(f"{part!r} is not a stage line number (python -m tools.stage_lines)")
        if int(part) in out:
            raise argparse.ArgumentTypeError(f"line {part} is named twice")
        out.append(int(part))
    return out


def add_game_options(ap):
    """The options of every sub-command that loads the game."""
    accounts.add_argument(ap)
    ap.add_argument("--captures", type=Path, nargs="+", metavar="DIR",
                    help="capture stream folders (default: every folder of the work folder's captures/streams)")
    ap.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR",
                    help="login replies from the fetch sessions beside the captures (as tools.records transfer)")
    ap.add_argument("--seeds", type=int, default=3, help="test battles a formation plays (the template's seed first)")
    ap.add_argument("--ults", choices=("backstage", "auto"), default="backstage")
    ap.add_argument("--buff-date", default="auto", help="as tools.lineup")
    ap.add_argument("--workers", type=int, default=None, help="worker processes (default: tools.run_cost's)")
    ap.add_argument("--history", choices=("on", "off"), default="on",
                    help="log the battles to the history store (check: always off)")
    ap.add_argument("--season", type=int, default=frontier.SEASON)
    ap.add_argument("--when", default="now", help="the clock for the phase and the hires: now, YYYY-MM-DD or epoch")


def add_scope_options(ap):
    """Which stages `plan` and `run` take, and where the stage files are."""
    ap.add_argument("--ahead", type=int, default=None, metavar="N",
                    help=f"the next N stages of each line from its position (default {AHEAD})")
    ap.add_argument("--all", action="store_true", help="every stage from the position to the line's end or phase cap")
    ap.add_argument("--lines", type=_lines_arg, default=None, metavar="L[,L]",
                    help="only these stage lines, by number (default: the lines in progress)")
    ap.add_argument("--stage", type=int, action="append", default=None, metavar="ID",
                    help="a Stage ID, whatever the position (repeatable; not with --ahead, --all or --lines)")
    add_out_option(ap)


def add_out_option(ap):
    ap.add_argument("--out-dir", type=Path, default=None, metavar="DIR",
                    help="the ladder folder, holding <acct>/stages/ (default: ladder/ in the main work folder)")


def build_parser():
    ap = argparse.ArgumentParser(prog="tools.ladder", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    pp = sub.add_parser("plan", help="what a run would play: the stages in scope, their stored formations, the "
                                     "battles (plays and writes nothing)")
    rp = sub.add_parser("run", help="play the stages that are not saved with today's inputs and write their files")
    for p in (pp, rp):
        add_game_options(p)
        add_scope_options(p)
    rp.add_argument("--rerun", action="store_true", help="play the stages saved with today's inputs too")
    cp = sub.add_parser("check", help="does the pooled, timed play equal what tools.records transfer plays? "
                                      "(one stage, played twice, nothing logged)")
    add_game_options(cp)
    tp = sub.add_parser("report", help="the ladder from the account's stage files (no game load)")
    accounts.add_argument(tp)
    add_out_option(tp)
    tp.add_argument("--verbose", action="store_true", help="one line per stage under its line")
    # read by frontier.load_context and records._setup; there is no --uid: --acct names the account
    ap.set_defaults(uid=None, account="newest")
    return ap


def _check_scope(ap, args):
    if args.stage and (args.ahead is not None or args.all or args.lines is not None):
        ap.error("--stage names its stages: not with --ahead, --all or --lines")
    if args.ahead is not None and args.all:
        ap.error("--ahead and --all are two scopes: give one")
    if args.ahead is not None and args.ahead < 1:
        ap.error("--ahead must be 1 or more")


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    try:
        if args.command == "report":
            accounts.resolve(ap, args.acct)
            return cmd_report(args)
        if args.seeds < 1:
            ap.error("--seeds must be 1 or more")
        if args.workers is not None and args.workers < 1:
            ap.error("--workers must be 1 or more")
        if args.command != "check":
            _check_scope(ap, args)
        try:
            lineup.check_account_from(args.account_from)
        except ValueError as e:
            ap.error(str(e))
        accounts.resolve(ap, args.acct)  # exit 2: no --acct, or a name the registry does not hold
        if args.workers is None:
            try:
                args.workers = run_cost.default_workers()
            except ValueError as e:
                ap.error(str(e))
        if args.command == "plan":
            return cmd_plan(args)
        if args.command == "run":
            return cmd_run(args, sys.argv[1:] if argv is None else list(argv))
        return cmd_check(args)
    except (InsideRepoError, UsageError) as e:
        print(e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
