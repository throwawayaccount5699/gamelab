"""OPT-68: the pure parts of the push plan: a lineup's identity, the cover of the stages ahead, the plan file and
its check.

Why. Winning one of the coming stages does not take a new team each time: a lineup that wins a stage often wins many
of the next ones. The push plan carries our own lineups from the stages below and reports the fewest that cover the
stages ahead. `tools/push.py` reads the store and plays the battles; this module holds what needs neither, so the
command, its tests and the site read one definition.

The cover's order is fewest segments, then fewest stages without a lineup, then least summed battle seconds, then the
lineup's id. A segment is a run of stages played with one lineup. A stage counts as one of these:

- searched: it has an entry in `wins`. When no lineup wins it, it is a segment of its own, `OPEN`, and splits the cover;
- not searched: it has no entry. A lineup may run across it when it won on both sides (the segment's `unverified`
  names it); else it is a segment of its own, `UNKNOWN`.

One plan file per account (version 1; `plan_doc` builds it, `check_doc` checks it):

    {"version", "change_cost": None or the seconds a change costs,
     "inputs": {"acct", "uid", "state", "login_ms", "pack_hash", "engine_digest", "code_digest", "ults", "played_at"},
     "lines": [{"line", "kind", "position" (a stage number), "buff", "seeds": [...], "held_out": [seeds],
                "stages": [{"stage", "number", "played"}] in order,
                "segments": [{"status": "covered" | "open" | "unknown", "lineup": an id or None,
                              "source": "stored" | "carried" or None, "first", "last" (Stage IDs),
                              "unverified": [Stage IDs]}]}],
     "lineups": [{"id": "push:<16 hex>", "units", "artifact"}] by id,
     "played": [{"lineup", "stage", "battles": [battle], "held_out": [battle],
                 "stored": None or {"result", "damage", "secs"},
                 "accept" (optional): {"level", "chance", "battles", "by": "seconds" | "seeds"}}] by stage, then lineup}

- A battle is the ladder's: {"seed", "result", "damage", "ms", "secs"}; a win is `result == 1`, a host error None.
- `played` keeps the lost pairs too, so a later run plays no pair twice. `stored` is the store's battle of the pair
  on the line's first seed, to be compared with the one played.
- `accept` says that the lineup has passed the stage by the rule of `accept` (`push climb`): `chance` is that of winning
  another seed, `battles` how many it rests on. A pair with a lost search seed or a host error there has none.
- The segments of a line hold each of its stages exactly once, in order, and no segment holds a stage its lineup has
  a battle on `seeds` it did not win. A held-out loss does not end a segment.
- Every number is finite and fits 64 bits (`change_cost`: fits a float), and a battle's time is at most `MAX_SECS`.
- `buff` and `seeds` are the line's inputs; `inputs` are those of the whole file (the ladder's names).
- A stage's `played` is the ladder's `inputs.played` (gamelab/ladder.py): the text digest of what the stage's worker
  gets and shows, the hero records of the fielded heroes included, which `state` does not cover.

Standard library only, and no import of `tools`: the site may import it. No clock, no `random`, no file is read. It
sits outside `gamelab/sim/` for the reason `gamelab/ladder.py` gives.
"""
import hashlib
import json
import math
import sys
from fractions import Fraction
from typing import NamedTuple

from gamelab import ladder

VERSION = 1
LIMIT_SECS = 90  # a campaign battle's time limit: what a missing time counts as
OPEN, UNKNOWN = "open", "unknown"  # a segment's `lineup` where no lineup is given; no lineup id is one of them
MAX_SECS = 3600  # far above any battle: a time beyond it is no time
SOURCES = ("stored", "carried")
# (first win in less than these seconds, the chance that the same lineup wins another seed): counted over stored searches
BANDS = ((10, 0.999), (20, 0.992), (30, 0.965), (50, 0.91), (80, 0.83), (math.inf, 0.68))
LEVEL = 0.95  # the chance at which one battle is enough
ID_PREFIX = "push:"

DOC_KEYS = ("version", "change_cost", "inputs", "lines", "lineups", "played")
INPUT_KEYS = ("acct", "uid", "state", "login_ms", "pack_hash", "engine_digest", "code_digest", "ults", "played_at")
LINE_KEYS = ("line", "kind", "position", "buff", "seeds", "held_out", "stages", "segments")
STAGE_KEYS = ("stage", "number", "played")
SEGMENT_KEYS = ("status", "lineup", "source", "first", "last", "unverified")
LINEUP_KEYS = ("id", "units", "artifact")
PAIR_KEYS = ("lineup", "stage", "battles", "held_out", "stored")
STORED_KEYS = ("result", "damage", "secs")
ACCEPT_KEYS = ("level", "chance", "battles", "by")


class Segment(NamedTuple):
    """Stages `first` to `last` (Stage IDs) with one lineup; `lineup` is `OPEN` or `UNKNOWN` for a stage without one.
    `unverified` are the stages inside it that have no result for the lineup. `source` is `carried` for a segment
    with one or more stages on which the store has no win of its lineup."""
    lineup: str
    first: int
    last: int
    unverified: tuple = ()
    source: str = "stored"


def _whole(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _number(x):
    """Whether `x` is a finite number; an integer that no float holds is none (JSON may hold one of 400 digits)."""
    return (_whole(x) and abs(x) <= sys.float_info.max) or (isinstance(x, float) and math.isfinite(x))


def _time(x, most):
    return x is None or (_number(x) and 0 <= x <= most)


def lineup_id(units, artifact):
    """16 hex digits over a lineup: its heroes in order, every unit's kind, id and square, and the artifact id (None
    for none). The same for a stored `battles.units` and for the formation row made of it: a subordinate's hero (the
    fourth item) is not in it, and a pet's own subordinate counts as `pet`, whether it is written `["pet", tid,
    square]` (the store) or `["sub", tid, square, None]` (`tools.records.fit`). ValueError for no hero or a unit of
    another kind or shape."""
    kinds = {"hero": [], "sub": [], "pet": []}
    for u in units:
        if len(u) not in (3, 4) or u[0] not in kinds or not _whole(u[1]) or not _whole(u[2]):
            raise ValueError("a unit is not [hero | sub | pet, id, square]")
        kind = "pet" if u[0] == "sub" and len(u) == 4 and u[3] is None else u[0]
        kinds[kind].append([kind, u[1], u[2]])
    if not kinds["hero"]:
        raise ValueError("a lineup without a hero")
    if artifact is not None and not _whole(artifact):
        raise ValueError("the artifact is not an id")
    text = json.dumps([kinds["hero"] + kinds["sub"] + kinds["pet"], artifact], separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _exact(x, what):
    """`x` as a number that adds without rounding, so that a tie is a tie whatever the order of the sum."""
    if not _number(x) or x < 0:
        raise ValueError(f"{what} is not a finite number of at least 0")
    return x if isinstance(x, int) else Fraction(x)


def cover(stages, wins, secs, change_cost=None, played=None):
    """[Segment] over `stages` (Stage IDs in the order they are played; next to each other in the list is next to each
    other in play, whatever the ids).

    `wins` is {stage: {lineup: True | False}} of the stored battles: a stage without an entry (or None) was not
    searched, `{}` was searched and nobody won. `secs` is {stage: {lineup: seconds}}; a missing time counts as
    `LIMIT_SECS`. `played` is {stage: {lineup: True | False}} of what a run found: it replaces the stored result of
    that pair only, so a stage nobody searched stays so for the other lineups, but no segment crosses it with a
    lineup that lost it.

    Without `change_cost`: the fewest segments, then the fewest stages without a lineup, then the least summed
    seconds. With it: the least seconds plus `change_cost` a segment, then the fewest segments, then the fewest stages
    without a lineup. Such a stage counts `LIMIT_SECS` in both. Ties go to the smaller id from the first stage on, then
    to the longer segment. ValueError for a stage given twice, a result that is not a bool, or a time or cost that is
    not a finite number >= 0."""
    stages = list(stages)
    if len(set(stages)) != len(stages):
        raise ValueError("a stage is given twice")
    cost = None if change_cost is None else _exact(change_cost, "the cost of a change")
    played = played or {}
    results = [{**(wins.get(s) or {}), **(played.get(s) or {})} for s in stages]
    if any(not isinstance(won, bool) for row in results for won in row.values()):
        raise ValueError("a result is not True or False")  # the engine's `result` 2 is a loss, and true

    def total(segments, seconds, bare):
        return (segments, bare, seconds) if cost is None else (seconds + cost * segments, segments, bare)

    def plus(a, b):
        return (a[0] + b[0], a[1] + b[1], a[2] + b[2])

    def battle(i, lineup):
        s = (secs.get(stages[i]) or {}).get(lineup)
        return total(0, LIMIT_SECS if s is None else _exact(s, "a battle's time"), 0)

    start, bare = total(1, 0, 0), total(0, LIMIT_SECS, 1)
    # from the last stage back: best[i] is the least total of stages i on, hold[i][lineup] the same with that lineup
    # in play on stage i and its segment already counted
    n = len(stages)
    best, hold = [(0, 0, 0)] * (n + 1), [{} for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        later = hold[i + 1]
        for lineup, won in results[i].items():
            if won:
                rest = min(best[i + 1], later[lineup]) if lineup in later else best[i + 1]
                hold[i][lineup] = plus(battle(i, lineup), rest)
        winners = list(hold[i].values())
        if wins.get(stages[i]) is None:  # not searched: a lineup that wins further on may cross, never stop here
            for lineup, rest in later.items():
                if lineup not in results[i]:
                    hold[i][lineup] = plus(battle(i, lineup), rest)
        best[i] = plus(start, min(winners)) if winners else plus(bare, best[i + 1])

    out, i = [], 0
    while i < n:
        lineup = min((x for x, won in results[i].items() if won and plus(start, hold[i][x]) == best[i]), default=None)
        if lineup is None:
            out.append(Segment(UNKNOWN if wins.get(stages[i]) is None else OPEN, stages[i], stages[i]))
            i += 1
            continue
        first, unverified = i, []
        while lineup in hold[i + 1] and plus(battle(i, lineup), hold[i + 1][lineup]) == hold[i][lineup]:
            i += 1
            if lineup not in results[i]:
                unverified.append(stages[i])
        out.append(Segment(lineup, stages[first], stages[i], tuple(unverified)))
        i += 1
    return out


# ---- when a lineup has passed a stage ---------------------------------------------------------------------------

def chance(secs):
    """The chance that a lineup wins another seed of a stage it won in `secs`; no time counts as the slowest band."""
    return next(p for most, p in BANDS if most == math.inf or (secs is not None and secs < most))


class Verdict(NamedTuple):
    """`status`: "accepted", "lost", "error" (a host error, never a win) or "more" (other seeds are to be played first);
    `accept` is the file's key for an accepted pair, else None."""
    status: str
    accept: dict | None


def accept(pair, seeds, held_out, level=LEVEL, reserve=False):
    """The `Verdict` on a played pair of a line with these `seeds` and `held_out` seeds. One battle, on the first seed, is
    enough when its time gives a chance of `level` or more, but never for a `reserve`: a lineup that is tried because
    another one lost is picked for this seed. Else it must win every search seed and the first held-out one; the chance
    is then that of its first win, which may be below `level`. The other held-out battles decide nothing."""
    results = {b["seed"]: b["result"] for b in pair["battles"]}
    fresh = [b["result"] for b in pair["held_out"] if b["seed"] in held_out[:1]]
    first = next((b for b in pair["battles"] if b["seed"] == seeds[0]), None)
    p = chance(first["secs"]) if first else 0
    alone = first is not None and p >= level and not reserve
    decide = [*results.values(), *([] if alone else fresh)]
    if any(r not in (1, None) for r in decide):
        return Verdict("lost", None)
    if None in decide:
        return Verdict("error", None)
    if alone:
        return Verdict("accepted", {"level": level, "chance": p, "battles": 1, "by": "seconds"})
    if len(results) < len(seeds) or len(fresh) < len(held_out[:1]):
        return Verdict("more", None)
    return Verdict("accepted", {"level": level, "chance": p, "battles": len(decide), "by": "seeds"})


def holds(pair, seeds, held_out):
    """Whether the battles of a pair still support its key `accept`."""
    by_seconds = pair["accept"]["by"] == "seconds"
    won = {b["seed"] for b in pair["battles"] if b["result"] == 1}
    return (len(won) == len(pair["battles"]) and won.issuperset(seeds[:1] if by_seconds else seeds) and bool(won)
            and (by_seconds or all(b["result"] == 1 for b in pair["held_out"] if b["seed"] in held_out[:1])))


# ---- what the command and the site both read a plan with -------------------------------------------------------

def runs(segment, stages):
    """The stages of `segment` (a `Segment`) as lists of (Stage ID, number), cut wherever the numbers are not
    consecutive: a plan of named stages holds 5 and 8 without having looked at 6 and 7. `stages` are the line's
    (Stage ID, number) in order."""
    ids = [s for s, _ in stages]
    out = []
    for stage, number in stages[ids.index(segment.first):ids.index(segment.last) + 1]:
        if out and out[-1][-1][1] + 1 == number:
            out[-1].append((stage, number))
        else:
            out.append([(stage, number)])
    return out


def covered_by(doc):
    """{Stage ID: lineup id} of the stages of a checked plan file that count as covered: the segment has a lineup, and
    that lineup has a battle on every seed of the line (`check_doc`: it won each) or the key `accept`."""
    played = {(p["lineup"], p["stage"]): p for p in doc["played"]}
    out = {}
    for ln in doc["lines"]:
        ids = [s["stage"] for s in ln["stages"]]
        for s in ln["segments"]:
            for stage in ids[ids.index(s["first"]):ids.index(s["last"]) + 1]:
                p = played.get((s["lineup"], stage))
                if p and ("accept" in p or len(p["battles"]) == len(ln["seeds"])):
                    out[stage] = s["lineup"]
    return out


# ---- the plan file ---------------------------------------------------------------------------------------------

def plan_doc(inputs, lines, lineups, played, change_cost=None):
    """The plan file's dict, checked and as JSON holds it. `lines` are dicts with the keys of a file's line, its
    `stages` as (Stage ID, number, played digest) and its `segments` as `Segment`s; `lineups` are dicts with at least
    "id", "units" and "artifact" (a formation row will do; its other keys are not kept); `played` are dicts with the
    keys of a file's played pair. ValueError for what `check_doc` refuses."""
    out = []
    for ln in lines:
        segments = []
        for s in ln["segments"]:
            bare = s.lineup in (OPEN, UNKNOWN)
            segments.append({"status": s.lineup if bare else "covered", "lineup": None if bare else s.lineup,
                             "source": None if bare else s.source, "first": s.first, "last": s.last,
                             "unverified": list(s.unverified)})
        out.append({**{k: ln[k] for k in LINE_KEYS}, "segments": segments,
                    "stages": [dict(zip(STAGE_KEYS, s, strict=True)) for s in ln["stages"]]})
    doc = {"version": VERSION, "change_cost": change_cost, "inputs": {k: inputs[k] for k in INPUT_KEYS}, "lines": out,
           "lineups": sorted(({k: r[k] for k in LINEUP_KEYS} for r in lineups), key=lambda r: r["id"]),
           "played": sorted(({k: p[k] for k in (*PAIR_KEYS, *(["accept"] if "accept" in p else []))} for p in played), key=lambda p: (p["stage"], p["lineup"]))}
    return check_doc(json.loads(json.dumps(doc)))


def _list(obj, key, what):
    if not isinstance(obj[key], list):
        raise ValueError(f"{what}: `{key}` is not a list")
    return obj[key]


def _check_battles(pair, key, seeds, what):
    seen = []
    for b in _list(pair, key, what):
        ladder._need(b, ladder.BATTLE_KEYS, f"{what}, a battle")
        ladder._ints(b, ("seed",), f"{what}, a battle")
        ladder._ints(b, ("result",), f"{what}, a battle", none=True)
        if not ((b["damage"] is None or _number(b["damage"])) and _time(b["ms"], MAX_SECS * 1000)
                and _time(b["secs"], MAX_SECS)):
            raise ValueError(f"{what}, a battle: `damage`, `ms` or `secs` is not a plausible number")
        if b["seed"] not in seeds or b["seed"] in seen:
            raise ValueError(f"{what}: `{key}` has a seed twice or one that is not the line's")
        seen.append(b["seed"])


def _check_accept(pair, ln, what):
    a, what = pair["accept"], f"{what}, `accept`"
    ladder._need(a, ACCEPT_KEYS, what)
    ladder._ints(a, ("battles",), what)
    if not (_number(a["level"]) and 0 < a["level"] <= 1 and _number(a["chance"]) and 0 <= a["chance"] <= 1):
        raise ValueError(f"{what}: `level` or `chance` is not a chance")
    if not (a["by"] == "seeds" and a["battles"] >= len(ln["seeds"])
            or a["by"] == "seconds" and a["battles"] == 1 and a["chance"] >= a["level"]):
        raise ValueError(f"{what}: not by the seconds of one battle that reach the level, nor by every seed")
    if not holds(pair, ln["seeds"], ln["held_out"]):
        raise ValueError(f"{what}: a battle it rests on is missing or was not won")


def _check_line(ln, ids, what):
    """The Stage IDs of a line, checked."""
    ladder._need(ln, LINE_KEYS, what)
    ladder._ints(ln, ("line", "position"), what)
    if not isinstance(ln["kind"], str):
        raise ValueError(f"{what}: `kind` is not text")
    for k in ("seeds", "held_out"):
        ladder._int_list(ln, k, what)
    if len(set(ln["seeds"] + ln["held_out"])) != len(ln["seeds"] + ln["held_out"]):
        raise ValueError(f"{what}: a seed is given twice, or is a search seed and held out")
    for s in _list(ln, "stages", what):
        ladder._need(s, STAGE_KEYS, f"{what}, a stage")
        ladder._ints(s, ("stage", "number"), f"{what}, a stage")
        if not isinstance(s["played"], str):
            raise ValueError(f"{what}, a stage: `played` is not text")
    stages = [s["stage"] for s in ln["stages"]]
    at = 0
    for i, s in enumerate(_list(ln, "segments", what), 1):
        where = f"{what}, segment {i}"
        ladder._need(s, SEGMENT_KEYS, where)
        ladder._ints(s, ("first", "last"), where)
        ladder._int_list(s, "unverified", where)
        if stages[at:at + 1] != [s["first"]] or s["last"] not in stages[at:]:
            raise ValueError(f"{where}: does not start where the one before ends, or ends outside the line")
        end = stages.index(s["last"], at)
        if s["status"] == "covered":
            if s["lineup"] not in ids or s["source"] not in SOURCES:
                raise ValueError(f"{where}: covered by no lineup of the file, or of no known source")
            if any(x not in stages[at + 1:end] for x in s["unverified"]):
                raise ValueError(f"{where}: an unverified stage that is not between its ends")
        elif s["status"] not in (OPEN, UNKNOWN):
            raise ValueError(f"{where}: `status` is not covered, open or unknown")
        elif s["lineup"] is not None or s["source"] is not None or s["unverified"] or end != at:
            raise ValueError(f"{where}: a stage without a lineup is one stage and names none")
        at = end + 1
    if at != len(stages):
        raise ValueError(f"{what}: the segments do not hold every stage")
    return stages


def _check_numbers(doc):
    """ValueError for a number anywhere in `doc` but `change_cost` that is not finite or does not fit 64 bits: the
    readers divide, format and hand them to SQLite."""
    todo = [v for k, v in doc.items() if k != "change_cost"]
    while todo:
        x = todo.pop()
        if isinstance(x, dict):
            todo.extend(x.values())
        elif isinstance(x, list):
            todo.extend(x)
        elif (isinstance(x, float) and not _number(x)) or (_whole(x) and not -2 ** 63 <= x < 2 ** 63):
            raise ValueError("plan file: a number that is not finite or does not fit 64 bits")


def check_doc(doc):
    """`doc` when it is a version 1 plan file as the module's docstring describes it, else ValueError naming the first
    problem and no id."""
    if not isinstance(doc, dict):
        raise ValueError("plan file: not an object")
    if not _whole(doc.get("version")) or doc["version"] != VERSION:
        raise ValueError(f"plan file: not version {VERSION}")
    ladder._need(doc, DOC_KEYS, "plan file")
    _check_numbers(doc)
    if doc["change_cost"] is not None:
        _exact(doc["change_cost"], "plan file: `change_cost`")
    ladder._need(doc["inputs"], INPUT_KEYS, "inputs")
    ladder._ints(doc["inputs"], ("login_ms",), "inputs")
    ids = []
    for i, r in enumerate(_list(doc, "lineups", "plan file"), 1):
        what = f"lineup {i}"
        ladder._need(r, LINEUP_KEYS, what)
        if not all(isinstance(u, list) for u in _list(r, "units", what)):
            raise ValueError(f"{what}: a unit is not a list")
        try:
            right = ID_PREFIX + lineup_id(r["units"], r["artifact"])
        except (TypeError, ValueError) as e:
            raise ValueError(f"{what}: its units or artifact are not a lineup's") from e
        if r["id"] != right or right in ids:
            raise ValueError(f"{what}: its id is not that of its units, or is there twice")
        ids.append(right)
    line_of = {}
    for i, ln in enumerate(_list(doc, "lines", "plan file"), 1):
        for stage in _check_line(ln, ids, f"line {i}"):
            if stage in line_of:
                raise ValueError(f"line {i}: a stage is in the file twice")
            line_of[stage] = ln
    lost, pairs = {}, set()
    for i, p in enumerate(_list(doc, "played", "plan file"), 1):
        what = f"played pair {i}"
        ladder._need(p, PAIR_KEYS, what)
        ladder._ints(p, ("stage",), what)
        if p["lineup"] not in ids or p["stage"] not in line_of:
            raise ValueError(f"{what}: a lineup or stage the file does not hold")
        if (p["lineup"], p["stage"]) in pairs:
            raise ValueError(f"{what}: played twice")
        pairs.add((p["lineup"], p["stage"]))
        for key, seeds in (("battles", "seeds"), ("held_out", "held_out")):
            _check_battles(p, key, line_of[p["stage"]][seeds], what)
        if p["stored"] is not None:
            ladder._need(p["stored"], STORED_KEYS, f"{what}, `stored`")
            if (not all(p["stored"][k] is None or _number(p["stored"][k]) for k in STORED_KEYS)
                    or not _time(p["stored"]["secs"], MAX_SECS)):
                raise ValueError(f"{what}, `stored`: not numbers")
        if "accept" in p:
            _check_accept(p, line_of[p["stage"]], what)
        if any(b["result"] != 1 for b in p["battles"]):
            lost.setdefault(p["lineup"], []).append(p["stage"])
    for i, ln in enumerate(doc["lines"], 1):
        stages = [s["stage"] for s in ln["stages"]]
        for s in ln["segments"]:
            held = stages[stages.index(s["first"]):stages.index(s["last"]) + 1]
            if any(x in held for x in lost.get(s["lineup"], ())):
                raise ValueError(f"line {i}: a segment holds a stage its lineup did not win on every seed")
    return doc
