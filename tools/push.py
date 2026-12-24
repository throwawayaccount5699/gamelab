"""The push plan: our own lineups carried from the stages below to the stages ahead (OPT-68).

    .venv/bin/python -m tools.push plan --acct NAME [--ahead N | --all] [--lines L[,L]] [--stage ID ...]
                                        [--change-cost SECONDS]
    .venv/bin/python -m tools.push run --acct NAME [the same scope and cost] [--held-out N] [--history off]
    .venv/bin/python -m tools.push extend --acct NAME [the options of run, without --stage] [--follow K] [--plan]
    .venv/bin/python -m tools.push report --acct NAME [--show]
    .venv/bin/python -m tools.push played --acct NAME FOLDER
    .venv/bin/python -m tools.push backtest --engine DIGEST [--buff none] [--follow K]
    .venv/bin/python -m tools.push check --acct NAME [--sample N]

Why: a full search plays the teams of the pool and forgets them at the next stage, while a lineup that won the
stage below often wins the next stages too. The history store holds every searched battle with its squares, so a
lineup can be carried without a search. The stored rows only propose: the hosted engine plays every carried lineup
through the record ladder's path (`tools.ladder` `stage_task`, `play_stages`), with today's account.

`plan` reads the store's table and plays and writes nothing. The scope is the ladder's (`ladder.line_scope`,
`ladder.stage_scope`). A stage's rows come from the search runs (`SEARCH_TOOLS`) of this account, today's pack, the
stage's daily buff and `--ults`: site `team` on a run's first seed, on which the search plays every team once. A run of
another account, pack, buff or ults and a what-if run are left out and counted. The rows of today's inputs (`left_out`
has nothing against them, and the engine is today's) count from all these runs together: a battle is decided by its
inputs, and two rows that disagree all the same are counted and named, and a loss among them counts. A stage is "of
today" when a finished run has a result there and all its results are of today's inputs; a stored host error is no
result, so it neither makes a stage "of today" nor keeps it from being so. "Finished" says that a run completed, not
that it played every team. A lineup that fields a hero the account does not own today (an expired hire) is no candidate.
`gamelab.push.cover` makes the segments. The account is read once (`frontier.load_context`, without `ladder.context`'s
second read, which only a battle needs).

The rule of a stage, for `plan`, `run` and `extend`. "Earlier" are the rows not of today's inputs, of the newest finished
run that has such rows, else of the newest one; a lineup with a row of today on the stage is never an earlier candidate.
The status is that of a stage no candidate wins; with one that wins it is covered. The first row that fits holds:

    what the store and the file hold on the stage       status    candidates                          target of extend
    1  several fields                                   unknown   none                                no
    2  file: a lineup won every search seed             -         that one, and those of rows 4 to 8  no
    3  file: a lineup won some seeds, lost none         -         that one, and those of rows 4 to 8  yes
    4  today, finished, with a winner                   -         the winners of today                no
    5  today, only unfinished, with a winner            -         the winners of today and earlier    no
    6  today, finished, without a winner                open      the earlier winners                 until carried
    7  an earlier finished run, no winner of today      open      the earlier winners                 until carried
    8  nothing, or only unfinished runs                 unknown   the earlier winners                 until carried

"Until carried": until every lineup that `extend` would carry there has lost there with today's inputs, on the lead seed in
the store or in the file. A lineup that lost a seed in the file has lost the stage, whatever the store says of it. A
lineup may cross an `unknown` stage; only a loss of today's inputs keeps it from that, not an earlier one. The hint in
`plan` and `run` counts these targets by the same function (`carry_plan`), `plan` from the store alone: it reads no file.

`run` plays that plan with the newest login and writes `<push folder>/<acct>/plan.json` (`gamelab.push.plan_doc`; the
push folder is `push/` of the main work folder, or `--out-dir`). It prints the plan and the battle count first, then
plays each (lineup, stage) of it on the search's own seeds (`World.stage`: the template's, then `rng.battle_seeds`) and
on `--held-out N` seeds of `winprob.fresh_seeds` that are none of them, one stage a pool task. A lineup that does not
win every search seed of a stage has lost it: the cover is made again with that result and what is new in it is played,
until nothing is; no pair is played twice in one run. A host error is never a win. A lineup that the account cannot
field on a stage as stored (`stage_task`'s case is not `ok`, or not `exact`: other squares, another artifact) has lost
the stage without a battle. A held-out loss ends no segment; the report names its stage. The file is written after every
pass, beside and moved into place. `run` starts no search: for an `open` stage it prints the command. `--max-battles N`
(default 1,000) bounds one run, the battles of a stage that failed included: it plays what fits, keeps it and stops with
exit 1; the same command goes on from there. A limit below the battles of one stage plays nothing, and the least that
works is printed. A run whose login is older than the plan file's (an older `--captures` folder) plays nothing, leaves
the file as it is and says so (exit 1).

A smaller scope drops nothing from the file that is still of today's inputs (`FILE_KEYS`) and of the same change cost: a
line outside the scope stays as it is when the digest of each of its stages is unchanged, and a line in scope keeps its
other stages, which are covered again with the rest and not played. What cannot be kept is named. The output and the
last line of `run` are about its own scope, those of `report` about the whole file.

What a new run keeps from the file: nothing when the uid, account state, pack, engine, code or ults differ, nor of a
line whose buff or search seeds differ; else every stage whose `played` digest is the one its stored pairs give today
(`ladder.played_digest`: the battle data, the squares, the hero records), but not a pair with a host error. A new login
that changes none of that plays nothing. Another `--held-out` plays the missing held-out seeds only.

The battles go to the history store as one run of the tool `push` with source `transfer` and site `push`, unless
`--history off`. The last line of `run` and `report`,

    push plan of NAME: N of M stages ahead covered by L lineups; test battles won W of B; stored battles reproduced A of C

counts as covered only the stages whose lineup has won every search seed as played by `run`; W of B are the battles on
search seeds of every pair in the file, the lost pairs too; C are the played battles whose stored row was of today's
inputs (`left_out`, and today's engine), A those with the same result, damage and seconds. `report` reads the file and,
for the login the site holds (as the site's ladder panel) and for the names of `--show`, the site cache; it loads no
game. Under each segment it prints the held-out count and the exact lower bound of `winprob.estimate`.

`extend` is `run` with one pass before it: it carries the lineups of the stages below into the stages in scope that
have no winner of today's inputs, before any search. Its targets are those of the table above. Per line it takes the lineup the cover ends with below the first
target, and the `--follow K` (default 5) fastest winners of its base: the last stage in scope below the target with a
winner of today, in the store or, on every search seed, in the file. So it goes on from its own lineups once play has
passed the last searched stage. Each plays the line's first seed on every target, also past a stage it
lost, in one pool: that says where a search is needed at all. Then `run`'s passes play the missing seeds of what the
cover takes. A line without a base carries nothing and is named. The last lines give per line
the lead-seed wins and the stages where every carried lineup lost, with the search command for the first of them that
no other lineup covers, instead of the report's own line for every open stage; `extend` starts none. `--plan` prints the counts and plays and writes nothing. A segment's
source in the file is `carried` when the store has no win of its lineup on one or more of its stages, else `stored`.

Exit codes of `run`, `extend` and `report`: 0 (`extend`: also when no stage in scope is a target); 1 no login, template,
store, line in progress, (`report`) valid plan file or readable site cache or (`extend`) lineup to carry, a login older
than the plan file's, or the battle limit was reached;
2 usage;
3 a battle had a host error or a stage failed (the rest is written); 130 interrupted (what was played is kept).

`played` reads one capture folder of the account's own play against the plan file, plays nothing and asks for no
capture. A start (`winprob.read_rows`) counts for the stage its request names; it was played with the plan's lineup when
the first formation of the request holds the same units on the same squares and the same artifact as the lineup of the
stage's segment (their order is not compared). A try is won when an accepted end followed the start; that a start
without one is a lost try is ASSUMED, as in `tools.winprob`. A start whose end came on another connection counts as
lost too. The last line,

    plan stages played with the plan's lineup: N; won on the first try: W of N

takes the first start with the plan's lineup on each stage. A stage played with other lineups only is counted apart. A
capture that ends before the plan's login is counted all the same, and the output says so. A new `run` drops the stages
passed since, so `played` comes before it. Exit codes of `played`: 0, also when N is 0; 1 no valid plan file, pack or
request key, or a folder without streams or without a trace of its account; 2 usage; 13 the capture holds another
account.

`backtest` gives the same table's counts for every line the store holds for one engine digest, without an account and
without loading the game: the finished runs of the uid, pack and ults of the newest matching one (`--buff none`: runs
without a daily buff), and of these the newest on each stage. It prints per line

    line 2: S stages, fewest lineups L, lineups winning all W, per-stage fastest changes C

over the searched stages: L the different lineups of the cover, W the lineups that win every one of them, C how often
the lineup changes when each stage takes its fastest (`cover` at a change cost of 0, which keeps the lineup in play
on a tie of seconds). Stages without a winner are added as `open stages K`. A multi-field group cannot be told apart
without the game files. With `--follow K` it prints instead what carrying `K` candidates would have cost (`follow`):

    line 2: L lineups, X of S stages searched (N without a stored winner), B lead-seed battles against T

`plan` and `backtest` exit 0; 1 for no store, no run (`backtest`), no login or no line in progress (the reason on stderr); 2 usage,
also a store inside the repository.

`check` answers the question the design rests on: does a stored battle, turned into a formation and played through
the ladder's path on its own seed, give the stored result, damage and seconds? It reads the battles of site `team`
(the search's lead-seed enumeration) on the lines in progress, opened read-only, and leaves out and counts the rows
whose inputs are not today's (`left_out`): another pack; another account state (the uid, the state hash or the record
of a hero it fields: the state hash leaves the heroes out, READ IN CODE tools/lineup.py `account_state`); another
daily buff or `--ults` than the stage plays now; a stored host error, which has no result to compare. From the rest
it takes `--sample N` battles, spread evenly over the lines, then over the stages, by battle key (a hash, so neither
wins nor losses are preferred). It plays with the history off: nothing is written.

A sampled row is not compared, but counted by its case, when the ladder's path does not play it as stored: a hero
whose hire has expired since (`expired_hire`), another misfit of `records.fit`, `other_subs` (the template gives its
heroes other extra units) or `not_exact` (a unit moved to another square, or another artifact). The last line,

    push check: A of B stored battles reproduced (result, damage, seconds)

counts the compared ones. Exit codes: 0 when A = B and B > 0; 1 when a battle differs, none could be compared, or
there is no login, line in progress, store or stored row of today's inputs (the reason on stderr); 2 usage; 3 a
battle had a host error or a stage failed. Printed output holds counts only: no uid, hero id or Stage ID.
"""
import argparse
import contextlib
import hashlib
import json
import math
import os
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import paths, push as gp  # noqa: E402
from gamelab.paths import InsideRepoError, ensure_outside_repo, work_dir  # noqa: E402
from tools import accounts, frontier, history, ladder, lineup, nearby, records, run_cost, winprob  # noqa: E402

SAMPLE = 20  # the stored battles `check` plays when --sample names no number
MAX_BATTLES = 1000  # what one `run` plays at the most when `--max-battles` names no number
EXIT_OTHER = 13  # `played`: the capture holds another account (as tools.played)
FOLLOW = 5  # the fastest winners `extend` carries when --follow names no number
SEARCH_TOOLS = ("lineup", "stage_pngs")  # the tools whose runs enumerate a stage's teams at site `team`


# ---- a stored battle as a formation ----------------------------------------------------------------------------

def formation_units(units, tpl):
    """The units of a stored battle (`battles.units`: [kind, tid, square], written by tools/lineup.py `_log`) as the
    [kind, tid, square, superior] units `records.fit` reads. A `sub` gains its hero from `lineup.sub_units(tpl,
    heroes)`, whose order the store follows (READ IN CODE `_log`); `tpl` is `World.stage(...)["tpl"]` of a formation
    list that holds these heroes. The store calls both units of a camp pet `pet` (the pet, then its subordinate, READ
    IN CODE `_log`, `lineup.slot_units`), but `fit` reads the second one as a `sub` of nobody, so it becomes that.
    ValueError when the template's extra units of these heroes are not the stored ones, or for a third pet unit."""
    heroes = [u[1] for u in units if u[0] == "hero"]
    owners = [(h, x["unitKey"]["subordinate"]["tid"]) for h, x in lineup.sub_units(tpl, heroes)]
    if [t for _, t in owners] != [u[1] for u in units if u[0] == "sub"]:
        raise ValueError("the template gives these heroes other extra units than the stored battle has")
    if sum(u[0] == "pet" for u in units) > 2:
        raise ValueError("a stored battle has more than two pet units")
    owner, pets, out = iter(owners), 0, []
    for kind, tid, square in units:
        if kind == "sub":
            out.append(["sub", tid, square, next(owner)[0]])
        elif kind == "pet" and pets:
            out.append(["sub", tid, square, None])
        else:
            pets += kind == "pet"
            out.append([kind, tid, square, None])
    return out


def formation_row(id_, group, units, artifact):
    """A lineup as a row of `ladder.store_rows`'s shape: `units` as `formation_units` returns them, `artifact` the
    stored artifact id. The copy counts and `control` are None: no other player copied it."""
    return {"id": id_, "source": "carried", "group": group, "teams": 1, "units": units, "artifact": artifact,
            "copy_wins": None, "copy_tries": None, "control": None}


# ---- the store -------------------------------------------------------------------------------------------------

class NoStore(Exception):
    """There is no history store, or it has no battle tables: exit 1."""


@contextlib.contextmanager
def open_store():
    """The history store, read-only. NoStore when it is missing or has no tables; InsideRepoError inside the
    repository."""
    try:
        db = nearby.open_ro(history.history_dir(cli=True) / "battles.db")
    except FileNotFoundError:
        raise NoStore("no history store, so no stored battle") from None
    try:
        yield db
    except sqlite3.OperationalError as e:
        if "no such table" not in str(e):
            raise
        raise NoStore("the history store has no battle tables, so no stored battle") from None
    finally:
        db.close()


class Stored(NamedTuple):
    """One stored battle: `units` and `heroes` (the sha256 of each fielded hero's record) are parsed, `buff` is (id,
    level) of the daily buff."""
    key: str
    pack: str
    engine: str
    uid: int
    state: str
    buff: tuple
    ults: str
    seed: int
    units: list
    heroes: list
    artifact: object
    result: object
    damage: object
    secs: object
    error: object


def _battles(db, where, args):
    """[Stored] of the battles whose key the query `where` gives, by battle key."""
    rows = db.execute(
        "SELECT battle_key, pack_hash, engine_digest, uid, account_state, buff_id, buff_level, ults, seed, units, "
        f"hero_blobs, artifact_id, result, damage, battle_secs, error FROM battles WHERE battle_key IN ({where}) "
        "ORDER BY battle_key", args)
    return [Stored(key, pack, eng, uid, state, (bid, blv), json.loads(ults), seed, json.loads(units),
                   json.loads(blobs), art, res, dmg, secs, err)
            for key, pack, eng, uid, state, bid, blv, ults, seed, units, blobs, art, res, dmg, secs, err in rows]


def stored_battles(db, stage):
    """[Stored] of the distinct battles sighted at `stage` at site `team`, by battle key. (`sightings.stage` is
    text.)"""
    return _battles(db, "SELECT battle_key FROM sightings WHERE stage = ? AND site = 'team'", (str(stage),))


class Run(NamedTuple):
    """One search run: `buff` is (id, level) of its daily buff, `seed` its first seed, `lines` {Stage ID: its line},
    `finished` whether its work completed (`runs.finished_at`)."""
    run_id: str
    uid: int
    pack: str
    engine: str
    buff: tuple
    ults: str
    seed: int
    lines: dict
    what_if: bool
    finished: bool


def search_runs(db):
    """[Run] of the store's search runs, the newest first."""
    marks = ",".join("?" * len(SEARCH_TOOLS))
    out = []
    for run_id, uid, pack, eng, buff, ults, seeds, stages, options, finished in db.execute(
            "SELECT run_id, uid, pack_hash, engine_digest, buff, ults, seed_list, stages, options, finished_at FROM runs "
            f"WHERE tool IN ({marks}) ORDER BY started_at DESC, run_id", SEARCH_TOOLS):
        seeds, lines = json.loads(seeds or "[]"), json.loads(stages or "{}")
        if seeds and lines:
            out.append(Run(run_id, uid, pack, eng, tuple((json.loads(buff or "null") or (None, None))[:2]),
                           json.loads(ults or "null"), seeds[0], {int(k): v for k, v in lines.items()},
                           bool((json.loads(options or "null") or {}).get("what_if")), finished is not None))
    return out


def lead_rows(db, stage, runs):
    """Yields (run, [Stored]) for each of `runs` that holds battles of `stage` at site `team` on its first seed."""
    for run in runs:
        if stage in run.lines:
            rows = _battles(db, "SELECT battle_key FROM sightings WHERE stage = ? AND source = 'optimizer' "
                                "AND site = 'team' AND run_id = ?", (str(stage), run.run_id))
            rows = [b for b in rows if b.seed == run.seed]
            if rows:
                yield run, rows


class Rows(NamedTuple):
    """The stored rows of a stage over all its runs: `now` those of today's inputs, `older` the other candidates,
    `searched` whether a finished run holds the stage, `fresh` whether one with only results of today's inputs does,
    `disagree` how many battles of today's inputs have two different results."""
    now: list
    older: list
    searched: bool
    fresh: bool
    disagree: int


def _lineup_of(b):
    return gp.ID_PREFIX + gp.lineup_id(b.units, b.artifact)


def stage_rows(db, stage, runs, is_today):
    """The `Rows` of `stage` in `runs` (newest first). `is_today(row)`: was it played with today's inputs? `older` are the
    rows that were not, of the newest finished run with such rows, else of the newest one, without the lineups in `now`."""
    now, best, best_done, searched, fresh = {}, [], False, False, False
    for run, rows in lead_rows(db, stage, runs):
        results = [b for b in rows if b.error is None and b.result is not None]
        same = [b for b in results if is_today(b)]
        now.update((b.key, b) for b in same)
        searched |= run.finished
        fresh |= run.finished and bool(results) and len(same) == len(results)
        earlier = [b for b in results if not is_today(b)]
        if earlier and (not best or (run.finished and not best_done)):
            best, best_done = earlier, run.finished
    results, twice = {}, set()
    for b in now.values():
        key = _lineup_of(b), b.seed
        if results.setdefault(key, (b.result, b.damage, b.secs)) != (b.result, b.damage, b.secs):
            twice.add(key)
    have = {i for i, _ in results}
    return Rows(list(now.values()), [b for b in best if _lineup_of(b) not in have], searched, fresh, len(twice))


class Today(NamedTuple):
    """What a stored battle must have been played with: the pack, the account (`uid`, `state`, `heroes` {hero id:
    sha256 of its record}) and `ults`."""
    pack: str
    uid: int
    state: str
    heroes: dict
    ults: str


def left_out(b, today, buff):
    """Why the stored battle `b` was not played with today's inputs on a stage whose daily buff is `buff` (id, level):
    "another pack", "another account state", "another buff or ults", "a stored host error", else None."""
    if b.pack != today.pack:
        return "another pack"
    fielded = [today.heroes.get(u[1]) for u in b.units if u[0] == "hero"]
    if (b.uid, b.state) != (today.uid, today.state) or fielded != b.heroes:
        return "another account state"
    if b.buff != tuple(buff) or b.ults != today.ults:
        return "another buff or ults"
    if b.error is not None or b.result is None:
        return "a stored host error"
    return None


def spread(lines, n):
    """Up to `n` picks [(stage, row)] of `lines` ([{stage: [rows]}], one dict a line): evenly over the lines (a line
    with fewer rows leaves its share to the others), within a line over evenly spaced stages, and within a stage in
    the rows' order. The same input gives the same picks."""
    left = [sum(map(len, by_stage.values())) for by_stage in lines]
    quota = [0] * len(lines)
    while n > 0 and any(left):
        for i, k in enumerate(left):
            if n > 0 and k:
                quota[i], left[i], n = quota[i] + 1, k - 1, n - 1
    out = []
    for by_stage, q in zip(lines, quota):
        depth = 0
        while q:
            stages = sorted(s for s, rows in by_stage.items() if len(rows) > depth)
            take = min(q, len(stages))
            out += [(s, by_stage[s][depth]) for s in (stages[i * len(stages) // take] for i in range(take))]
            q, depth = q - take, depth + 1
    return out


# ---- the table: which stored lineup wins which stage ----------------------------------------------------------

class Table(NamedTuple):
    """`wins` and `secs` as `gamelab.push.cover` reads them ({stage: {lineup id: ...}}, searched stages only) and
    `lineups` {lineup id: (stored units, artifact id)}."""
    wins: dict
    secs: dict
    lineups: dict


def add_stage(table, stage, battles, owned=None):
    """Put the stored `battles` of a searched stage into `table`. A lineup with a stored host error there has no
    result, and one that fields a hero outside `owned` (None: every hero is) is no candidate."""
    wins, secs = table.wins.setdefault(stage, {}), table.secs.setdefault(stage, {})
    for b in battles:
        if b.error is not None or b.result is None:
            continue
        if owned is not None and any(u[0] == "hero" and u[1] not in owned for u in b.units):
            continue
        key = gp.ID_PREFIX + gp.lineup_id(b.units, b.artifact)
        wins[key] = wins.get(key, True) and b.result == 1
        if b.secs is not None:
            secs[key] = max(b.secs, secs.get(key, 0))
        table.lineups[key] = (b.units, b.artifact)


def covered(segments):
    return [s for s in segments if s.lineup not in (gp.OPEN, gp.UNKNOWN)]


def changes(segments):
    """How often the lineup changes along `segments`; stages without a lineup are passed over."""
    ids = [s.lineup for s in covered(segments)]
    return sum(a != b for a, b in zip(ids, ids[1:]))


def fastest_changes(stages, table):
    """`changes` when every stage takes its fastest stored winner."""
    return changes(gp.cover(stages, table.wins, table.secs, 0))


# ---- plan ------------------------------------------------------------------------------------------------------

def run_reasons(run, today, buffs):
    """Why a run gives no candidates: the set of reasons over the stages in scope it holds (`buffs` {stage: (id,
    level)}); empty when it does on every one of them."""
    out = set()
    if run.uid != today.uid:
        out.add("another account")
    if run.pack != today.pack:
        out.add("another pack")
    if run.what_if:
        out.add("a what-if")
    if run.ults != today.ults or any(run.buff != b for s, b in buffs.items() if s in run.lines):
        out.add("another buff or ults")
    return out


def by_segment(segments, stages, first, secs, names):
    """[(segment, its text in line-relative stage numbers)]: one line, or one for each run of consecutive stages when
    stages between them are not in the plan. Neighbouring stages without a lineup and of one status are one segment here.
    `secs` is {stage: {lineup id: seconds}}; `names` {lineup id: its number in this output}
    grows."""
    merged = []
    for s in segments:
        if merged and s.lineup in (gp.OPEN, gp.UNKNOWN) and merged[-1].lineup == s.lineup:
            merged[-1] = merged[-1]._replace(last=s.last)
        else:
            merged.append(s)
    out = []
    for s in merged:
        text = []
        for run in gp.runs(s, [(x, x - first + 1) for x in stages]):
            held, a, b = [x for x, _ in run], run[0][1], run[-1][1]
            where = f"  stage {a}" if a == b else f"  stages {a} to {b}"
            count = f"{len(held)} stage{'s' if len(held) > 1 else ''}"
            if s.lineup == gp.OPEN:
                text.append(f"{where}: open, no stored lineup wins ({count})")
            elif s.lineup == gp.UNKNOWN:
                text.append(f"{where}: unknown, no finished search ({count})")
            else:
                n = names.setdefault(s.lineup, len(names) + 1)
                known = [secs[x][s.lineup] for x in held if s.lineup in secs.get(x, ())]
                bare = len(set(held).intersection(s.unverified))
                text.append(f"{where}: lineup {n} ({count}"
                            + (f", {sum(known) / len(known):.1f} s a stage" if known else "")
                            + (f", {bare} unverified" if bare else "") + ")")
        out.append((s, "\n".join(text)))
    return out


class Candidates(NamedTuple):
    """What the store proposes for a scope: the `Table` of the stages a finished run holds, and `partial` {stage:
    {lineup id: won}} of those only unfinished ones do (their seconds are in the table); `stored` {stage: {(lineup id,
    seed): (result, damage, secs)}} of the rows of today's inputs; `fresh` the stages with a finished search of today's
    inputs; `blocked` the stages of several fields, which no lineup may cross; `not_owned` the lineups left out for a
    hero; `disagree` how many battles of today's inputs have two results; `runs` and `out` the search runs of these
    stages and a Counter of why some are left out."""
    table: Table
    stored: dict
    fresh: set
    blocked: set
    not_owned: set
    runs: int
    out: Counter
    partial: dict
    disagree: int

    def won(self, stage, lineup_):
        """Whether the store has a win of the lineup on the stage."""
        return bool((self.table.wins.get(stage) or self.partial.get(stage) or {}).get(lineup_))

    def today(self, stage):
        """{lineup id: won} of the stage's rows of today's inputs."""
        now = {i for i, _ in self.stored.get(stage, ())}
        rows = self.table.wins.get(stage) or self.partial.get(stage) or {}
        return {i: won for i, won in rows.items() if i in now}

    def known(self, more=(), played=None):
        """`cover`'s `played`: the partial searches, then `played` over them, and every lineup (the table's and `more`)
        lost on a stage of several fields."""
        out = {s: dict(x) for s, x in self.partial.items()}
        for s, x in (played or {}).items():
            out.setdefault(s, {}).update(x)
        return {**out, **{s: dict.fromkeys([*self.table.lineups, *more], False) for s in self.blocked}}


def candidates(db, runs, ctx, smap, scope, ults, buff_of):
    """The `Candidates` of `scope` ([`ladder.Line`]). `smap` is `records.stage_map`'s, `buff_of(stage)` the daily buff
    (id, level, ...) the stage plays today."""
    user = ctx["acc"]["user"]
    gone = set(accounts.expired_hires(user, ladder.clock(ctx), accounts.hire_days(ctx["lua"])))
    roster = {h.tid: hashlib.sha256(h.SerializeToString()).hexdigest() for h in user.heroes}
    today = Today(ctx["today"]["pack_hash"], ctx["today"]["uid"], ctx["today"]["state"], roster, ults)
    engine, owned = history.engine_digest(), set(roster) - gone
    single = {r[0] for rows in smap.values() for r in records.single_field(rows)}
    ids = [s for ln in scope for s in ln.stages]
    buffs = {s: tuple(buff_of(s)[:2]) for s in ids if s in single}
    why = {r.run_id: run_reasons(r, today, buffs) for r in runs if any(s in r.lines for s in buffs)}
    table, stored, fresh, not_owned, partial, disagree = Table({}, {}, {}), {}, set(), set(), {}, 0
    for stage, buff in buffs.items():
        fit = [r for r in runs if stage in r.lines and not run_reasons(r, today, {stage: buff})]
        got = stage_rows(db, stage, fit, lambda b: b.engine == engine and left_out(b, today, buff) is None)
        rows = got.now + got.older
        if not rows and not got.searched:
            continue
        add_stage(table, stage, got.now, owned)
        if got.fresh and any(table.wins[stage].values()):
            rows = got.now  # a finished search of today with a winner: no earlier candidate
        else:
            add_stage(table, stage, got.older, owned)
        stored[stage] = {}
        for b in got.now:
            stored[stage].setdefault((_lineup_of(b), b.seed), (b.result, b.damage, b.secs))
        if not got.searched:  # an earlier loss is no result of today: it keeps no lineup from crossing the stage
            now = {i for i, _ in stored[stage]}
            partial[stage] = {i: won for i, won in table.wins.pop(stage).items() if won or i in now}
            table.secs[stage] = {i: s for i, s in table.secs[stage].items() if i in partial[stage]}
        if got.fresh:
            fresh.add(stage)
        disagree += got.disagree
        not_owned |= {_lineup_of(b) for b in rows if any(u[0] == "hero" and u[1] not in owned for u in b.units)}
    return Candidates(table, stored, fresh, {s for s in ids if s not in single}, not_owned, len(why),
                      Counter(x for reasons in why.values() for x in reasons), partial, disagree)


def carry_plan(stages, c, change_cost, k, lost_today, asked=None, played=None, won=None, lost=None):
    """(the stages of a line that `extend` targets, the lineups it carries to them), by the module docstring's table: a
    stage without a winner of today, until every lineup carried has lost there. The one rule of `extend` and of the hint
    in `plan` and `run`. `stages` are the line's in scope, `lost_today(lineup id, stage)` says whether it has lost there with
    today's inputs. From the plan file (`plan` reads none): `asked`, the stages that may play (None: all); `played`, as
    `cover` reads it; `won` {stage: {lineup id: seconds}} of every search seed; `lost` {stage: {lineup id: False}}."""
    t, won, lost = c.table, won or {}, lost or {}
    played = c.known() if played is None else played

    def of_today(stage):
        """The `Table` of one stage's results of today: the store's, and the file's over them (a pair with some of the
        seeds won and none lost says nothing yet)."""
        wins = {**c.today(stage), **lost.get(stage, {}), **dict.fromkeys(won.get(stage, ()), True)}
        return Table({stage: wins}, {stage: {**t.secs.get(stage, {}), **won.get(stage, {})}}, {})
    has_winner = {s: s not in c.blocked and any(of_today(s).wins[s].values()) for s in stages}

    def carried_below(stage):
        """That of the cover's end below the stage, and the `k` fastest of the base."""
        below = stages[:stages.index(stage)]
        base = next((s for s in reversed(below) if has_winner[s]), None)
        if base is None:
            return []
        last = covered(gp.cover(below, t.wins, t.secs, change_cost, played))[-1:]
        return list(dict.fromkeys([s.lineup for s in last] + fastest(of_today(base), base, k)))
    targets = [s for s in stages if (asked is None or s in asked) and s not in c.blocked and not has_winner[s]]
    ids = []
    while targets:
        ids = carried_below(targets[0])
        # with nothing to carry to it, a stage of today with a finished search has had its search
        if not (all(lost_today(i, targets[0]) for i in ids) if ids else targets[0] in c.fresh):
            break
        targets.pop(0)
    targets = [s for s in targets if not ids or not all(lost_today(i, s) for i in ids)]
    return targets, ids if targets else []


def print_plan(scope, c, covers, names, carry):
    """The lines of `plan`: the scope, the segments and the runs. `covers` holds the segments of each line, `carry` {line:
    `carry_plan`'s result}."""
    for ln, segments in zip(scope, covers):
        first, stages = ln.row["first"], ln.stages
        several = sum(s in c.blocked for s in stages)
        print(f"{ln.row['kind']}: at stage {ln.position - first + 1}"
              + ("" if ln.live else " (the line is not in progress: its first stage)")
              + f"; stages in scope: {len(stages):,}; with stored battles: {sum(s in c.table.wins or s in c.partial for s in stages):,}; "
              f"of today's account state, engine and buff: {sum(s in c.fresh for s in stages):,}"
              + (f"; of several fields, left out: {several:,}" if several else ""))
        for _, text in by_segment(segments, stages, first, c.table.secs, names):
            print(text)
        print(f"  lineup changes: {changes(segments)}; with the fastest lineup of each stage: "
              f"{changes(gp.cover(stages, c.table.wins, c.table.secs, 0, c.known()))}")
        targets, ids = carry[ln.row["line"]]
        if ids:
            print(f"  stages without a winner of today's inputs: {len(targets):,}; before any search, "
                  "python -m tools.push extend carries the lineups below into them")
    print(f"search runs of these stages: {c.runs:,}; left out: {_counts(c.out)}"
          + (f"; lineups with a hero not owned today: {len(c.not_owned):,}" if c.not_owned else "")
          + (f"; stored battles of the same inputs that disagree: {c.disagree:,}" if c.disagree else ""))


def scope_of(ctx, smap, args):
    """[`ladder.Line`] of the scope options; `smap` is all `stage_scope` reads of a `records.World`."""
    if args.stage:
        return ladder.stage_scope(ctx, SimpleNamespace(smap=smap), args.stage)
    return ladder.line_scope(ctx, None if args.all else args.ahead or ladder.AHEAD, args.lines)


def cmd_plan(args):
    with open_store() as db:
        runs = search_runs(db)  # before the game loads: a store without tables is known at once
        ctx = frontier.load_context(args, lambda m: print(m, file=sys.stderr))
        if ctx is None:
            return 1
        smap = records.stage_map(ctx["lua"])
        scope = scope_of(ctx, smap, args)
        if not scope:
            print("push plan: no line in progress in the newest login", file=sys.stderr)
            return 1
        c = candidates(db, runs, ctx, smap, scope, args.ults, ctx["buff_for"])
    covers = [gp.cover(ln.stages, c.table.wins, c.table.secs, args.change_cost, c.known()) for ln in scope]
    names = {}
    sys.stdout.flush()
    seed = ctx["data"].seed  # the first search seed, as `World.stage` has it

    def lost_today(lineup_, stage):
        row = c.stored.get(stage, {}).get((lineup_, seed))
        return row is not None and row[0] != 1
    print_plan(scope, c, covers, names, {ln.row["line"]: carry_plan(ln.stages, c, args.change_cost, FOLLOW, lost_today)
                                         for ln in scope})
    held = sum(ln.stages.index(s.last) - ln.stages.index(s.first) + 1
               for ln, segments in zip(scope, covers) for s in covered(segments))
    print(f"push plan of {args.acct}: {held:,} of {sum(len(ln.stages) for ln in scope):,} stages ahead covered by "
          f"{len(names):,} lineups in the stored battles (nothing played)")
    return 0


# ---- the plan file ---------------------------------------------------------------------------------------------

def plan_path(args):
    """`<push folder>/<acct>/plan.json`. InsideRepoError inside the repository. Creates nothing."""
    from tools import capture_coverage
    root = Path(args.out_dir) if args.out_dir else capture_coverage.main_work() / "push"
    return ensure_outside_repo(root) / args.acct / "plan.json"


def read_plan(path):
    """The checked plan file, or None: no file, not JSON, or not what `gamelab.push.check_doc` accepts."""
    try:
        with open(path, encoding="utf-8") as f:
            return gp.check_doc(json.load(f))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def write_plan(path, doc):
    """Write a doc of `gamelab.push.plan_doc` beside `path` and move it into place: the file is whole or the old one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(doc, indent=1, sort_keys=True) + "\n")
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


# ---- run -------------------------------------------------------------------------------------------------------

FILE_KEYS = ("uid", "state", "pack_hash", "engine_digest", "code_digest", "ults")  # one differs: play all again


def file_inputs(acc, args):
    """The plan file's `inputs` of today, with no battle played yet."""
    from tools import stage_pngs  # lazy: it imports tools.lineup's heavier parts
    today = acc.ctx["today"]
    return {"acct": args.acct, "uid": today["uid"], "state": today["state"], "login_ms": today["login_ms"],
            "pack_hash": today["pack_hash"], "engine_digest": history.engine_digest(),
            "code_digest": stage_pngs.code_digest(), "ults": args.ults, "played_at": None}


def widen(ctx, scope, old):
    """(`scope` with the later stages the plan file `old` holds of its lines, [`ladder.Line`] of the file's lines that
    are not in `scope`). Stages below today's position are not kept."""
    mine, other = {ln.row["line"]: ln for ln in scope}, []
    for o in old["lines"]:
        try:
            full, = ladder.line_scope(ctx, None, [o["line"]])
        except ladder.UsageError:  # a line of another season
            continue
        ids = set(full.stages) & {s["stage"] for s in o["stages"]}
        if o["line"] in mine:
            ln = mine[o["line"]]
            mine[o["line"]] = ln._replace(stages=sorted(ids | set(ln.stages)))
        elif ids:
            other.append(full._replace(stages=sorted(ids)))
    return [mine[ln.row["line"]] for ln in scope], other


class Runner:
    """The state of one `run`: the lineups as formation rows (`forms`), the played pairs (`pairs` {(lineup id, stage):
    the file's pair}), the pairs lost without a battle in the file (`lost`: they do not fit, or their stage failed)
    and the counts. `scope` is covered, and only its stages in `asked` are played; `other` are the lines of the file
    outside it, of which `kept` {line: the file's line} stay as they are."""

    def __init__(self, acc, scope, c, args, inputs, asked, old=None, other=()):
        self.acc, self.scope, self.c, self.args = acc, scope, c, args
        self.inputs, self.asked, self.other, self.kept = dict(inputs), asked, other, {}
        held = {ln["line"]: len(ln["held_out"]) for ln in old["lines"]} if old else {}
        self.where = {r[0]: (group, r) for group, rows in acc.world.smap.items() for r in rows}
        self.line_of = {s: ln.row["line"] for ln in [*scope, *other] for s in ln.stages}
        self.lines, self.meta = {}, None
        for ln in [*scope, *other]:
            stage = next((s for s in ln.stages if self.single(s)), None)
            buff, seeds = None, []
            if stage is not None:
                prep = acc.world.stage(self.where[stage][1], [])
                self.meta = self.meta or prep["meta"]
                buff, seeds = list(prep["meta"]()["buff"]), list(prep["seeds"])
            n = held.get(ln.row["line"], 0) if ln in other else args.held_out
            if ln not in other and not asked.issuperset(ln.stages):  # its other stages keep their held-out battles
                n = max(n, held.get(ln.row["line"], 0))
            self.lines[ln.row["line"]] = (buff, seeds, winprob.fresh_seeds(n, seeds) if seeds else [])
        self.forms, self.pairs, self.lost = {}, {}, {}
        self.tried, self.digests = set(), {}  # `tried`: (lineup id, stage, seed)
        self.carry, self.broken = {}, set()  # {line: (`extend`'s targets, the lineups carried)}; the stages that failed
        self.unfit = self.stages_played = self.battles_played = self.host_errors = self.failed = 0
        self.battles_lost = 0  # sent to a stage that then failed

    # -- one stage --

    def single(self, stage):
        return bool(records.single_field(self.acc.world.smap[self.where[stage][0]]))

    def task(self, stage, ids):
        """`ladder.stage_task`'s (task, facts) of the lineups `ids` on `stage`."""
        group, row = self.where[stage]
        rows = [{**self.forms[i], "group": group} for i in sorted(ids)]
        prep = self.acc.world.stage(row, ladder.as_forms(rows))
        return ladder.stage_task(self.acc.world, row, group, rows, self.acc.expired, self.acc.hired, self.acc.levels,
                                 self.acc.template, prep=prep, ends=self.acc.ends)

    def digest(self, stage, ids):
        """The stage's `played` digest over the lineups `ids`, those with a played pair there."""
        key = (stage, frozenset(ids))
        if key not in self.digests:
            task, facts = self.task(stage, ids) if self.single(stage) else (None, [])
            self.digests[key] = ladder.played_digest(task, facts, self.acc.world.roster)
        return self.digests[key]

    def form(self, lineup_, stage):
        """Make the formation row of a stored lineup; False when the template gives its heroes other extra units."""
        if lineup_ not in self.forms:
            units, artifact = self.c.table.lineups[lineup_]
            group, row = self.where[stage]
            prep = self.acc.world.stage(row, [(lineup_, "carried", group, 1, units)])
            try:
                self.forms[lineup_] = formation_row(lineup_, None, formation_units(units, prep["tpl"]), artifact)
            except ValueError:
                return False
        return True

    # -- the file --

    def load(self, doc):
        """Keep of the file's pairs those that were played with today's inputs."""
        if doc is None or any(doc["inputs"][k] != self.inputs[k] for k in FILE_KEYS):
            return
        self.inputs["played_at"] = doc["inputs"]["played_at"]
        forms = {r["id"]: formation_row(r["id"], None, r["units"], r["artifact"]) for r in doc["lineups"]}
        by_stage = {}
        for p in doc["played"]:
            by_stage.setdefault(p["stage"], []).append(p)
        for ln in doc["lines"]:
            buff, seeds, held_out = self.lines.get(ln["line"], (None, None, None))
            if [ln["buff"], ln["seeds"]] != [buff, seeds]:
                continue
            for s in ln["stages"]:
                pairs = by_stage.get(s["stage"], ())
                if not pairs or self.line_of.get(s["stage"]) != ln["line"] or not self.single(s["stage"]):
                    continue
                ids = [p["lineup"] for p in pairs]
                self.forms.update((i, forms[i]) for i in ids)
                if self.digest(s["stage"], ids) != s["played"]:
                    continue
                for p in pairs:
                    if s["stage"] not in self.asked or all(b["result"] is not None for b in p["battles"] + p["held_out"]):
                        self.pairs[p["lineup"], s["stage"]] = {
                            **p, "held_out": [b for b in p["held_out"] if b["seed"] in held_out]}

        self.keep(doc)

    def keep(self, doc):
        """Keep the file's lines outside the scope whose every stage still has the digest of the file, from today's
        position on: the stages passed since are cut off."""
        old = {ln["line"]: ln for ln in doc["lines"]}
        for ln in self.other:
            o = old[ln.row["line"]]
            at = {}
            for i, stage in self.pairs:
                at.setdefault(stage, []).append(i)
            ahead = [s for s in o["stages"] if s["stage"] >= ln.stages[0]]
            if [s["stage"] for s in ahead] == ln.stages and [o["buff"], o["seeds"], o["held_out"]] == list(
                    self.lines[ln.row["line"]]) and all(
                    self.digest(s["stage"], at.get(s["stage"], ())) == s["played"] for s in ahead):
                segments = [{**s, "first": max(s["first"], ln.stages[0])} for s in o["segments"]
                            if s["last"] >= ln.stages[0]]
                for s in segments:
                    s["unverified"] = [x for x in s["unverified"] if x > s["first"]]
                o = self.kept[ln.row["line"]] = {**o, "stages": ahead, "segments": segments,
                                                 "position": ln.position - ln.row["first"] + 1}
                rows = {r["id"]: r for r in doc["lineups"]}
                for s in o["segments"]:  # a segment not played yet names a lineup without a pair
                    if s["lineup"] and s["lineup"] not in self.forms:
                        x = rows[s["lineup"]]
                        self.forms[x["id"]] = formation_row(x["id"], None, x["units"], x["artifact"])
            else:
                self.pairs = {k: p for k, p in self.pairs.items() if k[1] not in ln.stages}

    def doc(self, covers):
        lines, used = [], {i for i, _ in self.pairs} | {s.lineup for segs in covers for s in covered(segs)}
        at = {}
        for i, stage in self.pairs:
            at.setdefault(stage, []).append(i)
        for ln, segments in zip(self.scope, covers):
            buff, seeds, held_out = self.lines[ln.row["line"]]
            first = ln.row["first"]
            segments = [s._replace(source=self.source(ln, s)) for s in segments]
            lines.append({"line": ln.row["line"], "kind": ln.row["kind"], "position": ln.position - first + 1,
                          "buff": buff, "seeds": seeds, "held_out": held_out, "segments": segments,
                          "stages": [(s, s - first + 1, self.digest(s, at.get(s, ()))) for s in ln.stages]})
        for o in self.kept.values():
            segments = [gp.Segment(s["lineup"] or s["status"], s["first"], s["last"], tuple(s["unverified"]),
                                   s["source"] or "stored") for s in o["segments"]]
            used |= {s.lineup for s in covered(segments)}
            lines.append({**o, "segments": segments,
                          "stages": [(s["stage"], s["number"], s["played"]) for s in o["stages"]]})
        lines.sort(key=lambda ln: ln["line"])
        return gp.plan_doc(self.inputs, lines, [self.forms[i] for i in used if i in self.forms],
                           list(self.pairs.values()), self.args.change_cost)

    def source(self, ln, segment):
        """`carried` when the store has no win of the segment's lineup on one or more of its stages."""
        held = ln.stages[ln.stages.index(segment.first):ln.stages.index(segment.last) + 1]
        return "stored" if all(self.c.won(x, segment.lineup) for x in held) else "carried"

    # -- the passes --

    def results(self):
        """{stage: {lineup id: won}}: a pair with some of the search seeds played counts as won while it has won each
        of them, so that `next_pass` plays the others once the cover takes it."""
        out = {s: dict(x) for s, x in self.lost.items()}
        for (i, stage), p in self.pairs.items():
            out.setdefault(stage, {})[i] = bool(p["battles"]) and all(b["result"] == 1 for b in p["battles"])
        return self.c.known(self.forms, out)

    def winners(self):
        """{stage: {lineup id: mean seconds}} of the pairs that won every search seed."""
        out = {}
        for (i, stage), p in self.pairs.items():
            if len(p["battles"]) == len(self.lines[self.line_of[stage]][1]) and all(
                    b["result"] == 1 for b in p["battles"]):
                secs = [gp.LIMIT_SECS if b["secs"] is None else b["secs"] for b in p["battles"]]
                out.setdefault(stage, {})[i] = sum(secs) / len(secs)
        return out

    def lost_today(self, lineup_, stage):
        """Whether the lineup has lost the stage with today's inputs: in a pair of the file or of this run, because it
        cannot stand there as stored, or in the store on the line's first seed. A host error, a stage that failed and a
        loss of an earlier state are none."""
        pair = self.pairs.get((lineup_, stage))
        if pair is not None and pair["battles"]:
            return any(b["result"] not in (1, None) for b in pair["battles"])
        if stage not in self.broken and lineup_ in self.lost.get(stage, ()):
            return True
        row = self.c.stored.get(stage, {}).get((lineup_, self.lines[self.line_of[stage]][1][0]))
        return row is not None and row[0] != 1

    def aim(self, k):
        """{line: (`extend`'s targets, the lineups it would carry)} (`carry_plan`) of the scope, from the store and the
        file."""
        lost = {}
        for (i, stage), p in self.pairs.items():
            if any(b["result"] not in (1, None) for b in p["battles"]):
                lost.setdefault(stage, {})[i] = False
        played, won = self.results(), self.winners()
        return {ln.row["line"]: carry_plan(ln.stages, self.c, self.args.change_cost, k, self.lost_today, self.asked, played,
                                           won, lost) for ln in self.scope}

    def lead(self, k):
        """The tasks of `extend`'s first pass, one a target stage: the carried lineups without a result of today there, on
        the line's first seed. Sets `carry`; a lineup that does not fit a target is lost there. The targets are those of
        the module docstring's table: a stage without a winner of today, until every lineup carried has lost there."""
        tasks, self.carry = [], self.aim(k)
        for ln in self.scope:
            targets, ids = self.carry[ln.row["line"]]
            for stage in targets:
                todo = [i for i in ids if (i, stage) not in self.pairs and i not in self.lost.get(stage, ())
                        and not self.lost_today(i, stage)]
                made = [i for i in todo if self.form(i, stage)]
                task, facts = self.task(stage, made) if made else (None, [])
                fit = {f["id"] for f in facts if f["case"] == "ok" and f["exact"]}
                for i in todo:
                    if i not in fit:
                        self.lost.setdefault(stage, {})[i] = False
                        self.unfit += 1
                if fit:
                    tasks.append({**task, "formations": [f for f in task["formations"] if f["id"] in fit],
                                  "seeds": self.lines[ln.row["line"]][1][:1], "site": "push"})
        return tasks

    def next_pass(self):
        """(the segments of each line, the tasks of what they hold and was not played). Pairs that do not fit are
        lost on the way, and the cover is made again without them."""
        while True:
            played = self.results()
            t = self.c.table
            covers = [gp.cover(ln.stages, t.wins, t.secs, self.args.change_cost, played) for ln in self.scope]
            tasks, again = [], False
            for ln, segments in zip(self.scope, covers):
                _, seeds, held_out = self.lines[ln.row["line"]]
                for s in covered(segments):
                    for stage in ln.stages[ln.stages.index(s.first):ln.stages.index(s.last) + 1]:
                        if stage not in self.asked:
                            continue
                        pair = self.pairs.get((s.lineup, stage)) or {"battles": [], "held_out": []}
                        have = {b["seed"] for b in pair["battles"] + pair["held_out"]}
                        todo = [x for x in seeds + held_out if x not in have and (s.lineup, stage, x) not in self.tried]
                        if not todo:
                            continue
                        task = facts = None
                        if self.form(s.lineup, stage):
                            task, facts = self.task(stage, [s.lineup])
                        if not facts or facts[0]["case"] != "ok" or not facts[0]["exact"]:
                            self.lost.setdefault(stage, {})[s.lineup] = False
                            self.unfit += 1
                            again = True
                        else:
                            tasks.append({**task, "seeds": todo, "site": "push"})
            if not again:
                return covers, tasks

    def add(self, stage, battles):
        """Put the battles of one played stage into its pairs."""
        _, seeds, held_out = self.lines[self.line_of[stage]]
        for i, rows in battles.items():
            pair = self.pairs.get((i, stage))
            if pair is None:
                old = self.c.stored.get(stage, {}).get((i, seeds[0]))
                pair = self.pairs[i, stage] = {
                    "lineup": i, "stage": stage, "battles": [], "held_out": [],
                    "stored": None if old is None else dict(zip(gp.STORED_KEYS, old))}
            for key, order in (("battles", seeds), ("held_out", held_out)):
                pair[key] = sorted(pair[key] + [b for b in rows if b["seed"] in order],
                                   key=lambda b: order.index(b["seed"]))
            self.battles_played += len(rows)
            self.host_errors += sum(b["result"] is None for b in rows)
        self.stages_played += 1
        self.inputs["played_at"] = int(time.time())

    def play(self, tasks, log):
        world = self.acc.world
        pool = ladder.play_stages(tasks, self.args.workers, (str(work_dir()), world.roster, world.ults, log))
        ids = {t["stage"]: [f["id"] for f in t["formations"]] for t in tasks}
        sent = {t["stage"]: count_battles([t]) for t in tasks}
        self.tried |= {(i, t["stage"], x) for t in tasks for i in ids[t["stage"]] for x in t["seeds"]}
        try:
            for stage, battles, err in pool:
                if err is None:
                    self.add(stage, battles)
                    continue
                self.failed += 1
                self.battles_lost += sent[stage]
                self.broken.add(stage)
                self.lost.setdefault(stage, {}).update(dict.fromkeys(ids[stage], False))  # never a win, not in the file
                print(f"push: a stage failed: {err.split(':')[0]}", file=sys.stderr)  # the text may quote an id
        finally:
            pool.close()  # the workers stop and close their spools before the run is merged


def count_battles(tasks):
    return sum(len(t["seeds"]) * len(t["formations"]) for t in tasks)


def within(tasks, left):
    """The first of `tasks` that take `left` battles at the most."""
    out = []
    for t in tasks:
        left -= count_battles([t])
        if left < 0:
            break
        out.append(t)
    return out


def extend_counts(run, tasks):
    """([the line of each stage line of an `extend`], whether one has a target, the total line) before it plays the
    `tasks` of `Runner.lead`."""
    what, out, every, most = "without a winner of today's inputs", [], set(), 0
    for ln in run.scope:
        targets, ids = run.carry[ln.row["line"]]
        every.update(ids)
        n = count_battles(t for t in tasks if run.line_of[t["stage"]] == ln.row["line"])
        most += n
        out.append(f"{ln.row['kind']}: " + (
            f"no stage {what}" if not targets else
            f"{len(targets):,} stages {what}, {len(ids):,} lineups to carry, at the most {n:,} lead-seed battles" if ids
            else f"{len(targets):,} stages {what}, skipped: no stage below them has a winner of today's inputs"))
    total = sum(len(targets) for targets, _ in run.carry.values())
    return out, total > 0, (f"extend of {run.args.acct}: {total:,} stages {what}, {len(every):,} lineups to carry, at the "
                            f"most {most:,} lead-seed battles")


def carried_lines(run, covers):
    """(what `extend` says after the report, whether a search command is in it): per line the lead-seed wins of the
    carried lineups on its targets, the stages where every one of them lost, and the search command for the first of
    these without another lineup."""
    out, searches = [], False
    for ln, segments in zip(run.scope, covers):
        targets, ids = run.carry[ln.row["line"]]
        if not targets or not ids:
            continue
        lead = run.lines[ln.row["line"]][1][0]
        pairs = {s: [run.pairs[i, s] for i in ids if (i, s) in run.pairs] for s in targets}
        got = [b["result"] for s in targets for p in pairs[s] for b in p["battles"] if b["seed"] == lead]
        lost = [s for s in targets if all(run.lost_today(i, s) for i in ids)]
        first = ln.row["first"]
        out.append(f"{ln.row['kind']}: carried lineups won {got.count(1):,} of {len(got):,} lead-seed battles"
                   + (f"; every one lost on {_numbers([s - first + 1 for s in lost])}" if lost else ""))
        bare = {s.first for s in segments if s.lineup in (gp.OPEN, gp.UNKNOWN)}
        search = next((s for s in lost if s in bare), None)
        if search is not None:
            searches = True
            out.append("  full search of the first without a lineup, not started: .venv/bin/python -m tools.stage_pngs "
                       f"STAGE --acct {run.args.acct} (STAGE: the Stage ID of stage {search - first + 1} of line "
                       f"{ln.row['line']}, python -m tools.stage_lines)")
    return out, searches


def cmd_run(args, argv):
    extend = args.command == "extend"
    path = plan_path(args)  # refused inside the repository before the game loads
    old = read_plan(path)
    box = {}

    def first(ctx):
        if args.stage:
            return min(args.stage)
        box["scope"] = scope_of(ctx, None, args)
        return next((s for ln in box["scope"] for s in ln.stages), None)
    with open_store() as db:
        runs = search_runs(db)
        acc = ladder.context(args, first)
        world = acc.world
        scope = box.get("scope") or scope_of(acc.ctx, world.smap, args)
        if not scope:
            print(f"push {args.command}: no line in progress in the newest login", file=sys.stderr)
            return 1
        asked = {s for ln in scope for s in ln.stages}
        inputs, other = file_inputs(acc, args), []
        if old and old["inputs"]["uid"] == inputs["uid"] and old["inputs"]["login_ms"] > inputs["login_ms"] and not (
                extend and args.plan):
            print(f"push {args.command}: the plan file is of a later login than this run's: it stays as it is, and nothing "
                  "is played", file=sys.stderr)
            return 1
        beyond = {s["stage"] for ln in old["lines"] for s in ln["stages"]} - asked if old else set()
        if old and old["change_cost"] == args.change_cost and all(old["inputs"][k] == inputs[k] for k in FILE_KEYS):
            scope, other = widen(acc.ctx, scope, old)
        rows = {r[0]: r for group_rows in world.smap.values() for r in group_rows}
        c = candidates(db, runs, acc.ctx, world.smap, scope, args.ults,
                       lambda s: world.stage(rows[s], [])["meta"]()["buff"])
    run = Runner(acc, scope, c, args, inputs, asked, old, other)
    run.load(old)
    covers, tasks = run.next_pass()
    sys.stdout.flush()
    lead = run.lead(args.follow) if extend else []
    if extend:
        lines, targets, total = extend_counts(run, lead)
        if not targets:
            print(f"extend of {args.acct}: every stage in scope has a winner of today's inputs, or the lineups to carry "
                  "have lost there (nothing played)" + (f"; battles of the plan not played yet: {count_battles(tasks):,} (python -m "
                                        "tools.push run)" if tasks else ""))
            return 0
        print("\n".join(lines))
        if not any(ids for _, ids in run.carry.values()):
            print("push extend: no lineup to carry: no stage in scope below the first one without a winner of today's "
                  "inputs has one, in the stored searches or in the plan file", file=sys.stderr)
            return 1
        print(total + (" (nothing played)" if args.plan else ""))
        if args.plan:
            return 0
        tasks = lead or tasks
    print_plan(scope, c, covers, {}, run.carry if extend else run.aim(FOLLOW))
    if beyond:
        kept = {s["stage"] for o in run.kept.values() for s in o["stages"]} | {s for ln in scope for s in ln.stages}
        print(f"stages of the plan file outside this scope: {len(beyond):,}; kept: {len(beyond & kept):,}"
              + ("" if beyond <= kept else "; the others are passed, or their inputs or the change cost are not today's"))
    print(f"played before with today's inputs: {sum(s in asked for _, s in run.pairs):,} pairs of a lineup and a stage; "
          f"to play: {len(tasks):,} stages, {count_battles(tasks):,} battles ({args.workers} workers); more only "
          + ("for the other seeds of what the plan takes and " if lead else "")
          + f"where a lineup loses, {args.max_battles:,} at the most")
    log = None
    start, interrupted, limited, passes, left = time.monotonic(), False, False, 0, []
    try:
        with run_cost.keep_awake() as sleep:
            while tasks:
                todo = within(tasks, args.max_battles - run.battles_played - run.battles_lost)
                left = tasks[len(todo):]
                limited = bool(left)
                if not todo:
                    break
                if not passes:
                    print(sleep)
                    log = lineup.history_run(args, "push", argv, run.meta, {s: run.line_of[s] for s in asked})
                else:
                    print(f"pass {passes + 1}: {len(todo):,} stages, {count_battles(todo):,} battles")
                passes += 1
                run.play(todo, {**log.log, "source": "transfer"} if log else None)
                covers, tasks = run.next_pass()
                write_plan(path, run.doc(covers))
                if limited:
                    break
    except KeyboardInterrupt:
        interrupted = True
        run.tried.clear()  # the file's segments are those of the pairs it holds
        covers, _ = run.next_pass()
    finally:
        lineup.history_finish(log)
    doc = run.doc(covers)
    if doc != old:
        write_plan(path, doc)
    sys.stdout.flush()
    print(f"played: {run.stages_played:,} stages, {run.battles_played:,} battles in {passes} passes, "
          f"{run_cost.mmss(time.monotonic() - start)}"
          + (f"; lineups that cannot stand on a stage as stored: {run.unfit:,}" if run.unfit else "")
          + (f"; battles with a host error: {run.host_errors:,}; stages that failed: {run.failed:,}"
             if run.host_errors or run.failed else ""))
    own, searches = carried_lines(run, covers) if extend else ([], False)
    print("\n".join(report_lines(doc, asked=asked, search=not searches) + own))
    if interrupted:
        print(f"push {args.command}: interrupted; what was played is saved and a new run goes on from there", file=sys.stderr)
        return 130
    if limited:
        if count_battles(left[:1]) > args.max_battles:
            print(f"push {args.command}: stopped: the limit of {args.max_battles:,} battles is below those of the next stage; "
                  f"--max-battles {max(count_battles([t]) for t in left):,} is the least that works", file=sys.stderr)
        else:
            print(f"push {args.command}: stopped at the limit of {args.max_battles:,} battles; what was played is saved: the "
                  "same command goes on from there, --max-battles N sets another limit", file=sys.stderr)
    return 3 if run.host_errors or run.failed else 1 if limited else 0


# ---- report ----------------------------------------------------------------------------------------------------

def _numbers(numbers):
    return f"stage{'s' if len(numbers) > 1 else ''} {', '.join(map(str, numbers))}"


def report_lines(doc, lineup_text=None, asked=None, search=True):
    """The lines of `report` from a checked plan file: the segments of each line with their held-out count and bound,
    the lineups when `lineup_text` (a function of a file's lineup) is given, and the count of the whole plan. With
    `asked` (Stage IDs) only the lines that hold one of them are printed and only these stages counted. `search`:
    name the search command of the open stages."""
    pairs = {(p["lineup"], p["stage"]): p for p in doc["played"]}
    if asked is None:
        asked = {s["stage"] for ln in doc["lines"] for s in ln["stages"]}
    names, out, total = {}, [], 0
    for ln in doc["lines"]:
        number = {s["stage"]: s["number"] for s in ln["stages"]}
        stages = list(number)
        if stages and not asked.intersection(stages):
            continue
        total += len(asked.intersection(stages))
        out.append(f"{ln['kind']}: at stage {ln['position']}; stages in the plan: {len(stages):,}")
        segments = [gp.Segment(s["lineup"] or s["status"], s["first"], s["last"], tuple(s["unverified"]))
                    for s in ln["segments"]]
        secs, lost = {}, {}
        for (i, stage), p in pairs.items():
            won = [b["secs"] for b in p["battles"] if b["result"] == 1 and b["secs"] is not None]
            if won:
                secs.setdefault(stage, {})[i] = sum(won) / len(won)
            if any(b["result"] != 1 for b in p["battles"]):
                lost.setdefault(stage, []).append(i)
        open_ = [number[s.first] for s in segments if s.lineup == gp.OPEN]
        first = stages[0] - number[stages[0]] + 1 if stages else 0
        for s, text in by_segment(segments, stages, first, secs, names):
            out.append(text)
            if s.lineup in (gp.OPEN, gp.UNKNOWN):
                continue
            held = [(x, pairs[s.lineup, x]) for x in stages[stages.index(s.first):stages.index(s.last) + 1]
                    if (s.lineup, x) in pairs]
            e = winprob.estimate([b["result"] for _, p in held for b in p["held_out"]])
            if e["n"]:
                bad = [number[x] for x, p in held if any(b["result"] not in (1, None) for b in p["held_out"])]
                out.append(f"    held-out: {e['wins']:,} of {e['n']:,} won; at least "
                           f"{math.floor(e['low'] * 1000) / 10:.1f}% a battle (95%)"
                           + (f"; lost on {_numbers(bad)}" if bad else ""))
        if lost:
            out.append(f"  a lineup lost a test battle on {_numbers([number[x] for x in stages if x in lost])}")
        if open_ and search:
            out.append(f"  full search of an open stage, not started: .venv/bin/python -m tools.stage_pngs STAGE --acct "
                       f"{doc['inputs']['acct']} (STAGE: the Stage ID of {_numbers(open_)} of line {ln['line']}, "
                       "python -m tools.stage_lines)")
    if lineup_text:
        by_id = {r["id"]: r for r in doc["lineups"]}
        out += [f"lineup {n}: {lineup_text(by_id[i])}" for i, n in names.items()]
    mine = [p for p in doc["played"] if p["stage"] in asked]
    battles = [b for p in mine for b in p["battles"]]
    seeds = {s["stage"]: ln["seeds"] for ln in doc["lines"] for s in ln["stages"]}
    lead = [(p["stored"], b) for p in mine if p["stored"] for b in p["battles"]
            if b["seed"] == seeds[p["stage"]][0] and b["result"] is not None]
    same = sum(all(old[k] == b[k] for k in gp.STORED_KEYS) for old, b in lead)
    if same < len(lead):
        out.append(f"stored battle differs: {len(lead) - same:,}")
    good = {s: i for s, i in gp.covered_by(doc).items() if s in asked}
    out.append(f"push plan of {doc['inputs']['acct']}: {len(good):,} of {total:,} stages ahead covered by "
               f"{len(set(good.values())):,} "
               f"lineups; test battles won {sum(b['result'] == 1 for b in battles):,} of {len(battles):,}; stored battles "
               f"reproduced {same:,} of {len(lead):,}")
    return out


def _site_cache():
    """The site cache, read-only, or None when there is none."""
    from gamelab.web import store
    path = store.site_dir() / "site.db"
    return sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) if path.is_file() else None


def newer_login(db, inputs):
    """Whether the site cache holds a later login of the file's account than the file (the site's ladder panel asks
    the same, gamelab/web/ladder.py `_stale`)."""
    meta = dict(db.execute("SELECT key, value FROM meta WHERE key IN ('account_name', 'account_login_ms')"))
    ms = str(meta.get("account_login_ms"))
    return meta.get("account_name") == inputs["acct"] and ms.isdigit() and inputs["login_ms"] < int(ms)


def namer(db):
    """A function of a file's lineup: its units by English name with their squares, and its artifact. What the site
    cache has no name for is "an unnamed unit"."""
    from gamelab.web import pages

    def text(r):
        names = pages.names_of(db, "unit", [u[1] for u in r["units"]])
        kinds = {"hero": "", "sub": "extra unit ", "pet": "pet "}
        units = [f"{kinds[u[0]]}{pages.plain_name(names, u[1])} sq {u[2]}" for u in r["units"]]
        art = pages.names_of(db, "artifact", [r["artifact"]]).get(r["artifact"])
        return ", ".join(units) + f" | artifact {art[0] if art and art[1] == 'en' else 'unnamed'}"
    return text


def cmd_report(args):
    doc = read_plan(plan_path(args))
    if doc is None:
        print("push report: no valid plan file of this account (python -m tools.push run)", file=sys.stderr)
        return 1
    db = _site_cache()
    if args.show and db is None:
        print("push report: no site cache, so no names (python -m tools.web build)", file=sys.stderr)
        return 1
    try:
        if db is not None and newer_login(db, doc["inputs"]):
            print("the plan is of an earlier login than the one the site holds: run it again (python -m tools.push run)")
        print("\n".join(report_lines(doc, namer(db) if args.show else None)))
    except sqlite3.Error as e:
        print(f"push report: the site cache cannot be read ({type(e).__name__}): python -m tools.web build",
              file=sys.stderr)
        return 1
    finally:
        if db is not None:
            db.close()
    return 0


# ---- played ------------------------------------------------------------------------------------------------------

def same_team(units, artifact):
    """What two lineups are compared by: their units in any order (a pet's own extra unit counts as `pet`, as in
    `gamelab.push.lineup_id`) and the artifact, 0 as none."""
    return (sorted(("pet" if u[0] == "sub" and len(u) == 4 and u[3] is None else u[0], u[1], u[2]) for u in units),
            artifact or None)


def count_played(doc, rows):
    """Counter over the starts `rows` [(followed, Stage ID or None, units, artifact)] in capture order against a checked
    plan file: "starts", "plan starts" (on a stage of the plan), and in stages "plan" (played with the plan's lineup),
    "first" (of these, won on the first try with it), "other" (with other lineups only) and "bare" (the plan has no
    lineup there)."""
    teams = {r["id"]: same_team(r["units"], r["artifact"]) for r in doc["lineups"]}
    want = {}
    for ln in doc["lines"]:
        stages = [s["stage"] for s in ln["stages"]]
        for s in ln["segments"]:
            want.update((x, teams.get(s["lineup"])) for x in stages[stages.index(s["first"]):stages.index(s["last"]) + 1])
    c, first, seen = Counter(starts=len(rows)), {}, set()
    for followed, stage, units, artifact in rows:
        if stage not in want:
            continue
        c["plan starts"] += 1
        seen.add(stage)
        if want[stage] is not None and same_team(units, artifact) == want[stage]:
            first.setdefault(stage, followed == "win")
    c["plan"], c["first"] = len(first), sum(first.values())
    c["bare"] = sum(want[s] is None for s in seen)
    c["other"] = len(seen) - len(first) - c["bare"]
    return c


def start_rows(rows):
    """`count_played`'s rows of `winprob.read_rows`'s. A start without a request, or not on a campaign stage, names no
    stage; one of several fields is never a plan's lineup."""
    out = []
    for followed, _, item in rows:
        up = item[1] if item else None
        stage = up.arg.stageID if up is not None and up.arg.WhichOneof("body") == "stageID" else None
        team = up.fields[0].self if stage is not None and len(up.fields) == 1 else None
        out.append((followed, stage, records.formation_units(team.slotUnits) if team is not None else [],
                    records._fairy(team) if team is not None else None))
    return out


def cmd_played(args, uid):
    from tools import played
    doc = read_plan(plan_path(args))
    if doc is None:
        print("push played: no valid plan file of this account (python -m tools.push run)", file=sys.stderr)
        return 1
    try:
        pool, key = played._pool_key()
    except OSError:
        print("push played: no decoded pack in the work folder (python -m tools.decode_pkg)", file=sys.stderr)
        return 1
    if key is None:
        print("push played: no request key in the work folder (keys/request.key)", file=sys.stderr)
        return 1
    dns = sorted(args.folder.glob("*_dn.bin"))
    held = set(accounts.folder_uids(args.folder, pool, key))
    if held - {uid}:
        print(f"push played: the capture holds another account than {args.acct}: refused", file=sys.stderr)
        return EXIT_OTHER
    if not held:
        print("push played: the folder holds no streams, or nothing in them names an account", file=sys.stderr)
        return 1
    c = count_played(doc, start_rows(winprob.read_rows(dns, pool, key)))
    last = max((s.t1 for s in accounts.segments(args.folder, pool, key) if s.t1 is not None), default=None)
    print(f"stage starts in the capture: {c['starts']:,}; on stages of the plan: {c['plan starts']:,}")
    if last is not None and last < doc["inputs"]["login_ms"]:
        print("the capture ends before the plan's login: nothing in it was played from this plan")
    print(f"plan stages played with other lineups only: {c['other']:,}; on which the plan has no lineup: {c['bare']:,}")
    print(f"plan stages played with the plan's lineup: {c['plan']:,}; won on the first try: {c['first']:,} of "
          f"{c['plan']:,}")
    return 0


# ---- backtest --------------------------------------------------------------------------------------------------

def backtest_table(db, engine):
    """({line: [searched Stage IDs in order]}, Table, Counter of the runs left out) of the finished runs of `engine` without a
    daily buff, or None when there is none. Only the uid, pack and ults of the newest of them count."""
    runs = [r for r in search_runs(db) if r.engine == engine and r.finished]
    good = [r for r in runs if r.buff == (None, None) and not r.what_if]
    if not good:
        return None
    same = [r for r in good if (r.uid, r.pack, r.ults) == (good[0].uid, good[0].pack, good[0].ults)]
    out = Counter({"another buff": sum(r.buff != (None, None) for r in runs),
                   "a what-if": sum(r.what_if and r.buff == (None, None) for r in runs),
                   "another account, pack or ults": len(good) - len(same)})
    lines, table = {}, Table({}, {}, {})
    for stage in sorted({s for r in same for s in r.lines}):
        run, rows = next(lead_rows(db, stage, same), (None, []))
        if run is not None:
            lines.setdefault(run.lines[stage], []).append(stage)
            add_stage(table, stage, rows)
    return lines, table, +out


def backtest_line(line, stages, table):
    segments = gp.cover(stages, table.wins, table.secs)
    every = set.intersection(*({x for x, won in table.wins[s].items() if won} for s in stages))
    bare = sum(s.lineup == gp.OPEN for s in segments)
    return (f"line {line}: {len(stages)} stages, fewest lineups {len({s.lineup for s in covered(segments)})}, "
            f"lineups winning all {len(every)}, per-stage fastest changes {fastest_changes(stages, table)}"
            + (f", open stages {bare}" if bare else ""))


def fastest(table, stage, k):
    """The `k` fastest winners of a searched stage: least seconds (a missing time counts as the limit), then the id."""
    secs = table.secs[stage]
    return sorted((x for x, won in table.wins[stage].items() if won),
                  key=lambda x: (secs.get(x, gp.LIMIT_SECS), x))[:k]


class Followed(NamedTuple):
    """`follow`'s result: the lineups that were carried, the stages searched, the battles on the lead seed (searches
    included), and how many of the carried battles have no stored row and count as lost."""
    lineups: list
    searched: list
    battles: int
    missing: int


def follow(stages, table, k):
    """What `extend` with `k` candidates would have played along the searched `stages`, read from their stored
    lead-seed rows: search the first stage (every row of it is a battle), let its `k` fastest winners play on, each
    until its first loss, take the one that gets furthest, search the stage where the last of them stopped, and so
    on. After a searched stage without a winner the candidates of the last one that had some play on."""
    candidates_, lineups, searched, battles, missing, i = [], [], [], 0, 0, 0
    while i < len(stages):
        ends = {}
        for x in candidates_:
            j = i
            while j < len(stages):
                battles += 1
                missing += x not in table.wins[stages[j]]
                if not table.wins[stages[j]].get(x):
                    break
                j += 1
            seconds = sum(table.secs[s].get(x, gp.LIMIT_SECS) for s in stages[i:j])
            ends[x] = (-j, seconds, x)
        if ends:
            best = min(ends, key=ends.get)
            reach = -ends[best][0]
            if reach > i or (searched and searched[-1] == i - 1 and table.wins[stages[i - 1]].get(best)):
                lineups.append(best)
            i = reach
            if i == len(stages):
                break
        searched.append(i)
        battles += len(table.wins[stages[i]])
        candidates_ = fastest(table, stages[i], k) or candidates_
        i += 1
        if i == len(stages) and table.wins[stages[-1]] and any(table.wins[stages[-1]].values()):
            lineups.append(candidates_[0])
    return Followed(lineups, [stages[j] for j in searched], battles, missing)


def follow_line(line, stages, table, k):
    f = follow(stages, table, k)
    n = len(set(f.lineups))
    bare = sum(not any(table.wins[s].values()) for s in f.searched)
    return (f"line {line}: {n} lineup{'' if n == 1 else 's'}, {len(f.searched)} of {len(stages)} stages searched "
            f"({bare} without a stored winner), "
            f"{f.battles:,} lead-seed battles against {sum(len(table.wins[s]) for s in stages):,}"
            + (f"; without a stored row, counted as lost: {f.missing:,}" if f.missing else ""))


def cmd_backtest(args):
    with open_store() as db:
        got = backtest_table(db, args.engine)
    if got is None or not got[0]:
        print("push backtest: the store holds no search run of this engine digest without a daily buff",
              file=sys.stderr)
        return 1
    lines, table, out = got
    print(f"search runs left out: {_counts(out)}")
    for line, stages in sorted(lines.items()):
        print(follow_line(line, stages, table, args.follow) if args.follow else backtest_line(line, stages, table))
    return 0


# ---- check -----------------------------------------------------------------------------------------------------

def check_tasks(acc, picks):
    """(tasks, {battle key: Stored} of the battles in them, Counter of the cases that are not compared) for the picks
    of `spread`: one `ladder.stage_task` a stage and stored seed, whose formation ids are the battle keys."""
    by_stage = {}
    for stage, b in picks:
        by_stage.setdefault(stage, []).append(b)
    tasks, want, cases = [], {}, Counter()
    for stage, battles in by_stage.items():
        group, row = ladder.stage_row(acc.world, stage)
        # the raw units name the heroes, which is all `World.stage` reads to complete the template's extra units
        prep = acc.world.stage(row, [(b.key, "carried", group, 1, b.units) for b in battles])
        by_seed = {}
        for b in battles:
            try:
                form = formation_row(b.key, group, formation_units(b.units, prep["tpl"]), b.artifact)
            except ValueError:
                cases["other_subs"] += 1
                continue
            by_seed.setdefault(b.seed, []).append((b, form))
        for seed, pairs in by_seed.items():
            task, facts = ladder.stage_task(acc.world, row, group, [f for _, f in pairs], acc.expired, acc.hired,
                                            acc.levels, acc.template, prep=prep, ends=acc.ends)
            for (b, _), fact in zip(pairs, facts):
                case = fact["case"] if fact["case"] != "ok" or fact["exact"] else "not_exact"
                if case == "ok":
                    want[b.key] = b
                else:
                    cases[case] += 1
            forms = [f for f in task["formations"] if f["id"] in want]
            if forms:
                tasks.append({**task, "seeds": [seed], "formations": forms})
    return tasks, want, cases


def compare(want, got):
    """Counter over the stored battles `want` ({key: Stored}) against the played ones `got` ({key: battle row}):
    "same", "differ", "result", "damage" and "seconds" (which of the three differ), "host error" (a result None or no
    battle at all, because its stage failed)."""
    c = Counter()
    for key, b in want.items():
        p = got.get(key)
        if p is None or p["result"] is None:
            c["host error"] += 1
            continue
        differ = [what for what, x, y in (("result", p["result"], b.result), ("damage", p["damage"], b.damage),
                                          ("seconds", p["secs"], b.secs)) if x != y]
        c.update(differ or ["same"])
        c["differ"] += bool(differ)
    return c


def _counts(counter):
    return "; ".join(f"{k} {v:,}" for k, v in sorted(counter.items())) or "none"


def cmd_check(args):
    args.history = "off"  # a check is not a result: no history run is opened and no battle is logged
    with open_store() as db:
        acc = ladder.context(args)
        world = acc.world
        live = frontier.classify_lines(acc.ctx["progress"], acc.ctx["catalog"], acc.ctx["phase"])[0]
        if not live:
            print("push check: no line in progress in the newest login", file=sys.stderr)
            return 1
        account = acc.ctx["today"]
        today = Today(lineup.pack_hash(), account["uid"], account["state"],
                      {h: hashlib.sha256(blob).hexdigest() for h, blob in world.roster.items()}, args.ults)
        lines, out, total = [], Counter(), 0
        for row, _, _ in live:
            by_stage = {}
            for stage in range(row["first"], row["last"] + 1):
                battles = stored_battles(db, stage)
                map_row = ladder.stage_row(world, stage)[1] if battles else None
                if map_row is None:
                    continue
                buff = world.stage(map_row, [])["meta"]()["buff"][:2]
                total += len(battles)
                for b in battles:
                    why = left_out(b, today, buff)
                    if why:
                        out[why] += 1
                    else:
                        by_stage.setdefault(stage, []).append(b)
            lines.append(by_stage)
    usable = total - sum(out.values())
    print(f"stored battles of the {len(live)} lines in progress: {total:,}; of today's inputs {usable:,}; "
          f"left out: {_counts(out)}")
    if not usable:
        print("push check: no stored battle of today's pack and account state on the lines in progress",
              file=sys.stderr)
        return 1
    picks = spread(lines, args.sample)
    tasks, want, cases = check_tasks(acc, picks)
    got = {}
    failed = 0
    for _, battles, err in ladder.play_stages(tasks, args.workers, (str(work_dir()), world.roster, world.ults, None)):
        if err is not None:  # the error's text may quote an id: its type is printed
            failed += 1
            print(f"push check: a stage failed: {err.split(':')[0]}", file=sys.stderr)
            continue
        got.update((key, rows[0]) for key, rows in battles.items())
    c = compare(want, got)
    kinds = Counter(k for b in want.values() for k in {u[0] for u in b.units})
    pet_subs = sum(sum(u[0] == "pet" for u in b.units) == 2 for b in want.values())
    engine = history.engine_digest()
    sys.stdout.flush()
    print(f"sampled {len(picks)} on {len({s for s, _ in picks})} stages of {sum(map(bool, lines))} lines; "
          f"not compared: {_counts(cases)}")
    print(f"compared {len(want)}: stored wins {sum(b.result == 1 for b in want.values())}, with a subordinate "
          f"{kinds['sub']}, with a camp pet {kinds['pet']} "
          f"(with the pet's own subordinate {pet_subs}), of today's engine "
          f"{sum(b.engine == engine for b in want.values())}")
    if c["differ"]:
        print(f"differ: {c['differ']} (result {c['result']}, damage {c['damage']}, seconds {c['seconds']})")
    if c["host error"]:
        print(f"battles with a host error: {c['host error']}; stages that failed: {failed}")
    print(f"push check: {c['same']} of {len(want)} stored battles reproduced (result, damage, seconds)")
    if c["host error"]:
        return 3
    return 0 if want and c["same"] == len(want) else 1


# ---- the command line ------------------------------------------------------------------------------------------

def _positive(text):
    try:
        n = int(text)
    except ValueError:
        n = 0
    if n < 1:
        raise argparse.ArgumentTypeError(f"{text!r} is not a whole number of 1 or more")
    return n


def _count(text):
    return 0 if text == "0" else _positive(text)


def _seconds(text):
    try:
        x = float(text)
    except ValueError:
        x = -1
    if not math.isfinite(x) or x < 0:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of seconds of 0 or more")
    return x


def build_parser():
    ap = argparse.ArgumentParser(prog="tools.push", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    # conflict_handler: `ladder.add_scope_options` describes `--out-dir` as the ladder's folder
    pp = sub.add_parser("plan", conflict_handler="resolve",
                        help="the stages ahead with the fewest lineup changes, from the stored battles (plays and "
                             "writes nothing)")
    rp = sub.add_parser("run", conflict_handler="resolve",
                        help="play that plan with the newest login and write the account's plan file")
    ep = sub.add_parser("extend", conflict_handler="resolve",
                        help="carry the lineups of the stages below into the stages without a winner of today's inputs, "
                             "then the same as run (starts no search)")
    for p in (pp, rp, ep):
        ladder.add_game_options(p)
        ladder.add_scope_options(p)
        p.add_argument("--change-cost", type=_seconds, default=None, metavar="SECONDS",
                       help="the least battle time plus this much a lineup, instead of the fewest lineups (0: the "
                            "fastest lineup of each stage)")
    pp.add_argument("--out-dir", type=Path, default=None, help=argparse.SUPPRESS)
    for p in (rp, ep):
        p.add_argument("--held-out", type=_count, default=1, metavar="N",
                       help="play N more seeds that no search has seen on every stage of the plan (default 1)")
        p.add_argument("--max-battles", type=_positive, default=MAX_BATTLES, metavar="N",
                       help=f"stop after N battles at the most and keep them (default {MAX_BATTLES:,})")
    ep.add_argument("--stage", type=int, action="append", default=None, help=argparse.SUPPRESS)
    ep.add_argument("--follow", type=_positive, default=FOLLOW, metavar="K",
                    help="carry the K fastest winners of the last searched stage below, beside the plan's own lineup "
                         f"(default {FOLLOW})")
    ep.add_argument("--plan", action="store_true", help="print the counts; play and write nothing")
    tp = sub.add_parser("report", help="the plan from the account's plan file (no game load)")
    accounts.add_argument(tp)
    tp.add_argument("--show", action="store_true", help="also print the lineups by name with their squares")
    lp = sub.add_parser("played", help="how many stages of the plan a capture of the account's own play holds with the "
                                       "plan's lineup, and how many of them were won on the first try")
    accounts.add_argument(lp)
    lp.add_argument("folder", metavar="FOLDER", help="a capture folder with *_dn.bin streams "
                                                      "(WORK/captures/streams/<name>)")
    for p in (rp, ep, tp, lp):
        p.add_argument("--out-dir", type=Path, default=None, metavar="DIR",
                       help="the push folder, holding <acct>/plan.json (default: push/ in the main work folder)")
    bp = sub.add_parser("backtest", help="the same counts for every line the store holds for one engine (no account, "
                                         "no game load)")
    bp.add_argument("--engine", required=True, metavar="DIGEST", help="the engine digest of the runs")
    bp.add_argument("--buff", choices=("none",), default="none", help="the runs' daily buff: none")
    bp.add_argument("--follow", type=_positive, default=None, metavar="K",
                    help="what `extend` with K candidates would have searched and played instead of every stage")
    cp = sub.add_parser("check", help="does a stored battle, played through the ladder's path on its own seed, give "
                                      "the stored result, damage and seconds? (nothing logged)")
    ladder.add_game_options(cp)
    cp.add_argument("--sample", type=_positive, default=SAMPLE, metavar="N",
                    help=f"how many stored battles to play (default {SAMPLE})")
    # read by frontier.load_context and records._setup; there is no --uid: --acct names the account
    ap.set_defaults(uid=None, account="newest")
    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    try:
        if args.command == "backtest":
            return cmd_backtest(args)
        if args.command == "report":
            accounts.resolve(ap, args.acct)
            return cmd_report(args)
        if args.command == "played":
            from tools import played
            args.folder = played._work_arg(args.folder)
            if paths.repo_root_of(args.folder.resolve()) is not None:
                ap.error("FOLDER is inside the repository: captures live in the work folder")
            if not args.folder.is_dir():
                ap.error("FOLDER is not a directory")
            return cmd_played(args, accounts.resolve(ap, args.acct)[1])
        if args.command in ("plan", "run", "extend"):
            ladder._check_scope(ap, args)
        if args.command == "extend" and args.stage:
            ap.error("extend carries along a line: --ahead, --all or --lines, not --stage")
        if args.command == "plan":
            if args.out_dir is not None:
                ap.error("plan writes no file: --out-dir has nothing to name")
            if args.buff_date != "auto":
                ap.error("plan reads the buff at --when: not with --buff-date")
        if args.seeds < 1:
            ap.error("--seeds must be 1 or more")
        if args.workers is not None and args.workers < 1:
            ap.error("--workers must be 1 or more")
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
        if args.command in ("run", "extend"):
            return cmd_run(args, sys.argv[1:] if argv is None else list(argv))
        return cmd_plan(args) if args.command == "plan" else cmd_check(args)
    except NoStore as e:
        print(f"push {args.command}: {e}", file=sys.stderr)
        return 1
    except (InsideRepoError, ladder.UsageError) as e:
        print(e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
