"""What followed each captured battle start, and which starts a verdict can be compared on (SIM-21).

Why: the searches judge a team by battles the hosted engine plays from a start reply alone. Whether such a battle ends
as the real one did can only be counted over captured starts, and the recorded battles hold no lost stage attempt: the
client sends no end after a stage defeat. So what happened to a start is read from what follows it in its stream.

This module is the pure part: plain tuples in, counts and lines out. `tools.verdict` reads the captures.

What followed a start (`pair`), and what it counts as (`classify`):

- an accepted end: the end's result. An accepted end goes before a refused one of the same start.
- a refused end and no accepted one: a loss, the server accepted no win.
- no end, then a next start of the module: a loss in a module of `SILENT_LOSS`. READ IN CODE (LD-15: the stage module's
  client sends nothing after a defeat).
- no end and no next start: apart, `no sequel`, however long the capture runs on. The battle clock stops while the scene is
  frozen (READ IN CODE, hu_game_module1.lua 83180-83216), so no time on the clock shows that a battle is over.
- no end in any other module: apart, `no end`. What those modules send after a loss is not known for all of them.
- an end whose control is not Auto (`enumx.BattleControlType`: Manual 1, Auto 2; READ IN CODE): apart, `not auto`. The
  engine's auto button does not stand for a player's casts. A refused end's control is the one of its request.
- a start whose version label is not known: apart, `no version`. Nothing says which pack plays it.
- a request that names no field: apart, `no field`. There is no team to play.

Every start is in exactly one class, so compared and apart add up to all starts. No line names a folder, an account, a
battle or a seed.

The influence level of a start (LD-15), over every module (`level_lines`). The counts are MEASURED by each run, no config
is read and no level, strength or battle group is printed:

1. how many starts carry a level, by module. A reply with no BtData counts as one without.
2. the same by request: own formation at the first attempt (`attemptCnt` 1) or a later one, or a record's formation.
3. how many starts are later attempts, by module.
4. how many levels are on a start with no earlier captured start of the same battle (the same account, module and battle
   group, by the server's time over all streams), and how many are at the highest value seen.
5. for each module with a level among its own first attempts that have an accepted end: the pairs of such starts of one
   account in which the start with the stronger enemy over own strength has the higher level, among the pairs on one
   line (a tower, a trial) and among those across lines. That own strength, the sum of the heroes' `gs`, is what the
   server compares is ASSUMED.
"""
import hashlib
import json
from collections import Counter, defaultdict, namedtuple
from fractions import Fraction
from itertools import combinations

from gamelab.hotfix import Versions

SILENT_LOSS = {"stage"}  # the modules whose client sends no end after a defeat
VICTORY = 1  # enumx.BattleResult
AUTO = 2  # enumx.BattleControlType

# Whom a start fights. The client takes the monster wave its module has set, else, with no opposing formation, the first wave
# of the battle group's field (hu_game_module1 71858-71894), so the group alone does not tell it and every module needs a rule.
# GROUP_ENEMY: the enemy is the group's. READ IN CODE: the stage's prepare and start set no wave (hu_game_module3
# 152964-153131, hu_game_common2 229891-229930, hu_game_module1 211185-211211), nor do the starts of tower and idolTower
# (hu_game_common2 18970-19002 and 22502-22532), and leaving a battle clears a wave that was set (hu_game_module1
# 212935-212985). The compared starts without an accepted end (25, all of the stage) rest on this code, not on an echo. MEASURED (1 run, the accepted ends decoded): the round built from the group has the
# waves, the scene and the field skill of the server's echo in 28 of 28 (stage), 14 of 14 (tower) and 5 of 5 (idolTower, whose
# echo has one wave where the field has several, all the same).
# ROOM_ENEMY: the enemy is the monster of the current room that the request names (READ IN CODE, hu_game_module4 44446-44481,
# hu_game_common3 69372-69385). MEASURED the same way: 7 of 7. A refused start has no echo that would show a stale room, so it
# is not played.
# A start of any other module is not played.
GROUP_ENEMY = {"stage", "tower", "idolTower"}
ROOM_ENEMY = {"maze"}

FOLLOWED = WIN, LOSS, REFUSED, NEXT = (  # the sequels, as they are printed
    "accepted win", "accepted loss", "refused end", "no end then a next start")
APART = ("no request", "no data", "no field", "no sequel", "no end", "not auto", "no version")
# Why a row has no play; the start stays in the count. The pack's config says the first two, the stream the others.
NO_ENEMY = UNKNOWN_ENEMY, NO_MONSTER, SEVERAL, DAMAGED, NO_ECHO = (
    "enemy not known", "monster not found", "monster found twice", "monster damaged", "monster not confirmed")
MULTI_FIELD, NO_GROUP = "multi-field", "unknown group"
UNPLAYED = (MULTI_FIELD, NO_GROUP, *NO_ENEMY)
OTHER_ENEMY = "other enemy"  # why a start that was played is still not counted as played
GIVEN, TAKEN = "given", "taken away"  # the kinds of a what-if
VERSION = 3  # of the head line, the rows and the end line
HEAD, ROW, END = "verdict-head", "verdict-row", "verdict-end"

# One start reply. place: (folder, stream number, frame number); mode, group, uid, level and own_gs come from the reply's
# BtData (mode None: it has none), attempt and record from the request (attempt None: there is none). record: the request
# plays a record's formation. sequel and the fields after it are set by `pair`; label is the version label of the start's own
# accepted end, digest that of the end's recorded battle, version the one `with_version` settles on. line: which tower or trial of
# the module the request names, else the module. earlier_level: the level of the latest earlier start of the same battle in the
# stream that had one. fields: how many the request names. input: a digest of what the battle is built from, the reply's
# BtData, the request's first team and the monster it names. no_enemy: why its enemy is not known, one of NO_ENEMY. echo:
# the `enemy_digest` of the rounds in the server's accepted end.
Start = namedtuple("Start", "place module mode group uid svr_ms attempt record level own_gs "
                            "sequel sequel_frame control label oppo_gs digest version line earlier_level fields input no_enemy echo",
                   defaults=(None, None, None, None, None, None, None, None, None, 1, None, None, None))
# An end: result None when the server refused it.
End = namedtuple("End", "module frame result control label oppo_gs digest echo", defaults=(None, None, None, None))


def pair(events):
    """(starts with their sequel, ends that belong to no start) of one stream's `Start` and `End` events in order.

    An end belongs to the latest start of its module. When that start has an accepted end already the end belongs to no
    start: it is never given to an older one, which the newer start had replaced."""
    starts, latest, orphans, levels = [], {}, 0, {}
    for e in events:
        i = latest.get(e.module)
        if isinstance(e, Start):
            if i is not None and starts[i].sequel is None:
                starts[i] = starts[i]._replace(sequel=NEXT, sequel_frame=e.place[2])
            latest[e.module] = len(starts)
            battle = (e.uid, e.module, e.group)
            starts.append(e._replace(earlier_level=levels.get(battle)))
            if e.level:
                levels[battle] = e.level
        elif i is None or starts[i].sequel in (WIN, LOSS):
            orphans += 1
        else:
            sequel = REFUSED if e.result is None else WIN if e.result == VICTORY else LOSS
            starts[i] = starts[i]._replace(sequel=sequel, sequel_frame=e.frame, control=e.control, label=e.label,
                                           oppo_gs=e.oppo_gs, digest=e.digest, echo=e.echo)
    return [s._replace(no_enemy=NO_ECHO) if s.module in ROOM_ENEMY and s.sequel == REFUSED and not s.no_enemy else s
            for s in starts], orphans


def with_version(start, folder_labels):
    """`start` with its version: the label of its own accepted end, else the one label of the own recorded battles of its
    capture folder, else None."""
    one = next(iter(folder_labels)) if len(folder_labels) == 1 else None
    return start._replace(version=start.label or one)


def classify(s):
    """(expected, None) of a start that can be compared, expected True for a win; (None, reason of `APART`) of another."""
    if s.attempt is None:
        return None, "no request"
    if s.mode is None:
        return None, "no data"
    if not s.fields:
        return None, "no field"
    if s.sequel is None:
        return None, "no sequel"
    if s.sequel == NEXT:
        if s.module not in SILENT_LOSS:
            return None, "no end"
    elif s.control != AUTO:
        return None, "not auto"
    if not s.version:
        return None, "no version"
    return s.sequel == WIN, None


def playable(s):
    """Whether `s` holds what a play needs, whatever followed it: a request with a team, a BtData and a version label."""
    return s.attempt is not None and s.mode is not None and bool(s.fields) and bool(s.version)


def key_of(place):
    """What a row calls a start: 16 hex digits of a digest of its place, so that no row and no log names a capture folder."""
    return hashlib.sha256("/".join(map(str, place)).encode("utf-8")).hexdigest()[:16]


def enemy_digest(module, rounds):
    """A digest of the enemy in `rounds`, one (monster waves, scene, field skill) a round. The idolTower's several waves count as
    the first when all are the same: that is what its client sends."""
    def waves(w):
        return w[:1] if module == "idolTower" and len(set(w)) == 1 else w
    said = [[waves([int(x) for x in w]), int(scene), int(skill)] for w, scene, skill in rounds]
    return hashlib.sha256(json.dumps(said).encode("ascii")).hexdigest()[:16]


def what_if(s):
    """(kind, level) of the second play of a start, None when it has none: without its level, or with the level that an
    earlier start of the same battle in the stream had."""
    if s.level:
        return TAKEN, 0
    return (GIVEN, s.earlier_level) if s.earlier_level else None


def base_row(s, pack, hotfix):
    """What every row of the start `s` says before it is played. kind: `start`, or the kind of a what-if. digest: the
    recorded battle of its accepted end, input: that of what it is built from, so that a row made from another capture
    is seen, with an accepted end or without."""
    expected, apart = classify(s)
    return {"key": key_of(s.place), "kind": "start", "module": s.module, "mode": s.mode, "class": apart or s.sequel,
            "expected": None if apart else "win" if expected else "loss", "label": s.version, "pack": pack, "hotfix": hotfix,
            "digest": s.digest, "input": s.input}


def judged(s, result):
    """The fields that compare the engine's `result` with what followed `s`; none when `s` is apart."""
    expected, apart = classify(s)
    if apart:
        return {}
    won = result == VICTORY
    if won == expected:
        return {"right": True}
    after = "no end" if s.sequel == NEXT else s.sequel
    return {"right": False, "miss": f"{'win' if won else 'loss'} predicted, {after}"}


def _parts(counts, order):
    return ", ".join(f"{k} {counts[k]}" for k in order if counts[k])


def list_lines(starts, errors, again, orphans):
    """The two lines of `tools.verdict list`."""
    modules = Counter(s.module for s in starts)
    streams = len({s.place[:2] for s in starts})
    followed, apart = Counter(), Counter()
    for s in starts:
        reason = classify(s)[1]
        if reason:
            apart[reason] += 1
        else:
            followed[s.sequel] += 1
    held = f" ({_parts(modules, sorted(modules))})" if modules else ""
    why = f" ({_parts(apart, APART)})" if apart else ""
    return [f"captured starts: {len(starts)} in {streams} streams{held}; error replies {errors}; seen again {again}; "
            f"ends with no start {orphans}",
            "what followed: " + ", ".join(f"{k} {followed[k]}" for k in FOLLOWED)
            + f"; apart {sum(apart.values())}{why}"]


def _of(starts, by):
    """"n of m" of the starts with a level."""
    some = [s for s in starts if by(s)]
    return f"{sum(1 for s in some if s.level)} of {len(some)}"


def _request_cell(s):
    if s.attempt is None:
        return "no request"
    if s.record:
        return "a record's formation"
    if not s.attempt:
        return "attempt not given"
    return "own formation, first attempt" if s.attempt == 1 else "own formation, later attempt"


def _strength_pairs(starts):
    """(out of order, pairs) on one line and across lines, over the pairs of one account."""
    c = Counter()
    for a, b in combinations(starts, 2):
        if a.uid != b.uid:
            continue
        where = "on" if a.line == b.line else "across"
        ra, rb = Fraction(a.oppo_gs, a.own_gs), Fraction(b.oppo_gs, b.own_gs)
        c[where] += 1
        c[where, "out"] += (ra > rb and a.level > b.level) or (rb > ra and b.level > a.level)
    return (f"out of order in {c['on', 'out']} of {c['on']} pairs on one line, "
            f"{c['across', 'out']} of {c['across']} across lines")


def level_lines(starts):
    """The lines of `tools.verdict levels` (module docstring)."""
    modules = sorted({s.module for s in starts})
    cells = defaultdict(list)
    for s in starts:
        cells[_request_cell(s)].append(s)
    shown = ["own formation, first attempt", "own formation, later attempt", "a record's formation"]
    shown += [c for c in ("attempt not given", "no request") if c in cells]
    later = Counter(s.module for s in starts if s.attempt and s.attempt > 1)
    first_ms = {}
    for s in starts:
        k = (s.uid, s.module, s.group)
        first_ms[k] = min(s.svr_ms, first_ms.get(k, s.svr_ms))
    levels = [s for s in starts if s.level]
    new = sum(1 for s in levels if s.svr_ms == first_ms[s.uid, s.module, s.group])
    top = sum(1 for s in levels if s.level == max(x.level for x in levels))
    lines = [
        f"starts with a level: {_of(starts, lambda s: True)}"
        + (" (" + ", ".join(f"{m} {_of(starts, lambda s: s.module == m)}" for m in modules) + ")" if modules else ""),
        "by request: " + "; ".join(f"{c} {_of(cells[c], lambda s: True)}" for c in shown),
        f"later attempts: {sum(later.values())}" + (f" ({_parts(later, sorted(later))})" if later else ""),
        f"with a level and no earlier captured start of the same battle: {new} of {len(levels)}; "
        f"at the highest value seen {top} of {len(levels)}, lower {len(levels) - top} of {len(levels)}"]
    first = [s for s in cells["own formation, first attempt"] if s.sequel in (WIN, LOSS)]
    named = sorted({s.module for s in first if s.level})
    for m in named:
        pairs = _strength_pairs([s for s in first if s.module == m and s.own_gs and s.oppo_gs])
        lines.append(f"level against strength ({m}): {pairs}")
    return lines if named else lines + [f"level against strength: {_strength_pairs([])}"]


# ---- the rows in a run's log, and what they add up to ---------------------------------------------------------------

class BadRows(ValueError):
    """Rows that cannot be read; the text is one line and quotes nothing of them."""


def parse_row(text):
    """The row of one line of JSON as `tools.verdict play` prints it, else BadRows."""
    try:
        r = json.loads(text)
        ok = (isinstance(r["key"], str) and r["kind"] in ("start", GIVEN, TAKEN)
              and sum(k in r for k in ("result", "error", "unplayed")) == 1
              and ("unplayed" not in r or r["unplayed"] in UNPLAYED) and ("error" not in r or r["error"].isidentifier())
              and ("result" not in r or all(type(r[k]) is int for k in ("result", "damage", "seconds"))
                                       and isinstance(r["enemy"], str)))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        ok = False
    if not ok:
        raise BadRows("a row that is not readable")
    return r


def end_line(head, texts):
    """The line after the rows: their number and the digest of the texts of the head and the rows, so that a cut or mixed log
    is seen."""
    return f"{END} rows {len(texts)} sha256 {hashlib.sha256(chr(10).join([head, *texts]).encode('ascii')).hexdigest()}"


def parse_log(data):
    """(head, rows) of the bytes of a run's log. Only lines that begin with one of the three words count; everything else in
    the log is left out. BadRows for a log that is not whole."""
    head, first, texts, rows, plays, ended = None, None, [], [], set(), False
    for line in data.split(b"\n"):
        line = line.removesuffix(b"\r")
        word, _, rest = line.partition(b" ")
        if word not in (HEAD.encode(), ROW.encode(), END.encode()):
            continue
        if ended:
            raise BadRows("a line after the end line")
        if (word == HEAD.encode()) != (head is None):
            raise BadRows("no head before the rows" if head is None else "two heads")
        if not line.isascii():
            raise BadRows("a line that is not ASCII")
        rest = rest.decode("ascii")
        if word == HEAD.encode():
            try:
                head, first = json.loads(rest), rest
                version = head["version"]
                ok = version != VERSION or (isinstance(head["engine"], str) and isinstance(head["code"], str)
                                            and all(isinstance(x, dict) for x in head["packs"].values()))
            except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                raise BadRows("a head that is not readable") from None
            if version != VERSION:
                raise BadRows(f"a head of another version than {VERSION}")
            if not ok:
                raise BadRows("a head that is not readable")
        elif word == ROW.encode():
            row = parse_row(rest)
            if (row["key"], row["kind"]) in plays:
                raise BadRows("two rows of one play")
            plays.add((row["key"], row["kind"]))
            texts.append(rest)
            rows.append(row)
        elif line.decode("ascii") != end_line(first, texts):
            raise BadRows("an end line that does not fit the head and the rows")
        else:
            ended = True
    if head is None:
        raise BadRows("no head")
    if not ended:
        raise BadRows("no end line: the log is cut")
    return head, rows


# What the rows say about a list of starts. right and total are Counters by module, changed and of by the kind of what-if, apart
# and missing (the starts not played) by reason. equal of ends: the accepted ends with the engine's outcome. errors: rows with
# an engine error; strangers: rows of no start in the list; wrong: a text for each wrong start.
Tally = namedtuple("Tally", "right total apart equal ends changed of missing errors strangers wrong")


def _other(head, here):
    """What the run's head does not share with this machine's, None when the rows count here."""
    if head["engine"] != here["engine"] or any(here["packs"].get(n) != x for n, x in head["packs"].items()):
        return "other engine"
    return "other code" if head["code"] != here["code"] else None


def _missing(s, rows, head, other, pack):
    """Why the start `s` is not played, None when it is. `rows`: its rows by kind; `pack`: the pack of its version here."""
    if pack not in head["packs"]:
        return "no pack"
    if not rows:
        return "no row"
    if other or not head["packs"][pack].get("hash"):
        return other or "other engine"
    mode = Versions(head["packs"][pack].get("label"), "", "").mode(s.version)
    want, second, first = base_row(s, pack, mode), what_if(s), rows.get("start")
    if any(r.get(k) != want[k] for r in rows.values() for k in want if k != "kind"):
        return "differs"
    if set(rows) - {"start", second and second[0]}:
        return "differs"
    why = first.get("unplayed") if first else None
    if first and why != s.no_enemy and (s.no_enemy or why in NO_ENEMY):
        return "differs"
    if why:
        return why
    said = judged(s, first["result"]) if first and "result" in first else {}
    if first and any(first.get(k) != said.get(k) for k in ("right", "miss")):
        return "differs"
    if s.echo and any(r.get("enemy") != s.echo for r in rows.values() if "result" in r or "enemy" in r):
        return OTHER_ENEMY
    alone = first is not None and "result" not in first  # no what-if follows a start that could not be built
    return None if first is not None and (alone or second is None or second[0] in rows) else "no row"


def tally(starts, rows, head, here, pack_of):
    """`Tally` of the rows of a run laid onto the starts of this machine. head: the run's head; here: this machine's, made the
    same way; pack_of(label): the pack of a version label here. The run itself counts its rows with this function too."""
    right, total, apart_of, changed, of, missing, wrong = *(Counter() for _ in range(6)), []
    equal = ends = 0
    other = _other(head, here)
    by = defaultdict(dict)
    for r in rows:
        by[r["key"]][r["kind"]] = r
    for s in starts:
        mine = by.pop(key_of(s.place), {})
        expected, apart = classify(s)
        why = _missing(s, mine, head, other, pack_of(s.version)) if playable(s) else "differs" if mine else None
        if why:
            missing[why] += 1
            mine = {}
        first, second = mine.get("start", {}), what_if(s) if playable(s) else None
        if second:
            again = mine.get(second[0], {})
            of[second[0]] += 1
            changed[second[0]] += "result" in first and "result" in again and first["result"] != again["result"]
        if apart:
            apart_of[apart] += 1
            continue
        total[s.module] += 1
        ended = s.sequel in (WIN, LOSS)
        ends += ended
        if not first:
            continue
        good = "result" in first and judged(s, first["result"])["right"]
        equal += ended and good and first.get("outcome_equal") is True
        right[s.module] += good
        if not good:
            engine = (f"engine error: {first['error']}" if "error" in first else
                      f"engine {'win' if first['result'] == VICTORY else 'loss'} (result {first['result']}) in "
                      f"{first['seconds']} s")
            wrong.append(f"wrong {first['key']} {s.module}, {s.sequel}, expected {'win' if expected else 'loss'}, "
                           f"{engine}, label {s.version}")
    return Tally(right, total, apart_of, equal, ends, changed, of, missing, sum("error" in r for r in rows),
                 sum(len(x) for x in by.values()), wrong)


def tally_lines(t):
    """The outcome lines of `tools.verdict check`."""
    def of(a, b):
        return f"{sum(a.values())} of {sum(b.values())}"
    held = f" ({', '.join(f'{m} {t.right[m]} of {t.total[m]}' for m in sorted(t.total))})" if t.total else ""
    why = f" ({_parts(t.apart, APART)})" if t.apart else ""
    lines = [f"verdicts from the start reply alone: right {of(t.right, t.total)} captured starts{held}; "
             f"apart {sum(t.apart.values())}{why}",
             f"the accepted end's result, damage and seconds: equal {t.equal} of {t.ends}",
             f"the server's level changed the result in {of(t.changed, t.of)} starts "
             f"(taken away {t.changed[TAKEN]} of {t.of[TAKEN]}, "
             f"given to a later start of the same battle {t.changed[GIVEN]} of {t.of[GIVEN]})"]
    if t.missing:
        lines.append(f"not played {sum(t.missing.values())} ({_parts(t.missing, sorted(t.missing))})")
    if t.strangers:
        lines.append(f"rows of no start here {t.strangers}")
    if t.errors:
        lines.append(f"rows with an engine error {t.errors}")
    return lines


def tally_code(t):
    """The exit code: 1 when the count is not whole or there is nothing to count, else 25 for a wrong start, else 0."""
    if not t.total or t.missing or t.strangers:
        return 1
    return 25 if t.wrong else 0
