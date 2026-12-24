"""OPT-66: the pure parts of the record ladder: play order, a formation's score, rank, pick, the stage file and its
check, the view of one line, and the report's lines.

Why. The saved stage verdicts are stale once the account has grown. The ladder plays each stage's stored
record formations with the newest login, about 30 battles a stage, and says how far the account climbs today by
copying, and with which team. `tools/ladder.py` plays the battles in the hosted engine; this module holds everything
that needs no engine, so the command, its tests and the site read one definition.

One file per stage passes between them (version 1; `stage_doc` builds it, `check_doc` checks it):

    {"version", "stage", "line", "kind", "number", "position", "group", "rule",
     "inputs": {"acct", "uid", "state", "login_ms", "pack_hash", "engine_digest", "code_digest", "ults", "buff",
                "seeds": [...], "forms", "played", "expired": [...], "played_at"},
     "status": a key of MARKS,
     "formations": ranked rows: {"id", "source", "case", "copy_wins", "copy_tries", "control"} and, for a played row
                   (case `ok`), {"team", "squares", "pet_squares", "artifact", "artifact_level", "artifact_from",
                   "moved", "ignored_subs", "exact", "hired", "hire_ends"}, the score {"wins", "seeds", "damage",
                   "ms", "errors"} and "battles": [{"seed", "result", "damage", "ms", "secs"}],
     "teams": the pick as one team {"heroes", "squares", "artifact"}, or [],
     "saved": {"verdict", "fresh"}}

- `teams` is what `tools.played --want FILE` reads (READ IN CODE tools/played.py `want_teams`, `compare`): `squares`
  are the hero squares in hero order and then the squares of the heroes' extra units. The pet squares stay in the
  row's `pet_squares`, because `compare` matches `squares[len(heroes):]` against the hero-subordinate squares only.
- A row's `wins`, `seeds`, `damage`, `ms` are the keys `gamelab/sim/search_key.py` `row(score, seeds, timed=True)`
  writes (OPT-65 part 1), with the same meaning: a win is `result == 1`, `ms` is the engine's `rounds[].battleMs`
  summed over the won battles only, damage sums every battle. The order is that module's key: more wins, then less
  time, then more damage. The ladder defines no second "fastest".
- A copied formation is another player's team with their squares; nothing is searched. `exact` is false when a unit
  was moved, a stored unit was not played, a played unit stands on a square the record did not give, or the artifact
  was replaced, and the report counts those picks.
- `inputs.login_ms` is the newest login a run found the file's inputs in: `tools.ladder run` brings it forward in a
  fresh file without a battle, and never back. `inputs.played_at` is when its battles ran.
- `inputs.played` is a digest, per stage, of what the stage's worker gets and shows: the
  battle data and team, each played formation, the hero record of every hero a played formation fields, and each
  row's fit facts (`tools.ladder.played_digest`). `state` does not cover the hero records.
- Hired heroes. `inputs.expired` is the sorted hero ids whose hire has expired **and** that
  a stored formation of the stage fields, so a file goes stale exactly when the expired status of a hero its
  formations field changes, in either direction, with or without a new login. A played row's `hire_ends` is the
  earliest end, in seconds, among the hired heroes it fields (None when `hired` is empty): a reader with a clock can
  say that a pick's hire has ended since the run. The test is the client's, strict: ended when `hire_ends < now`
  (READ IN CODE tools/accounts.py, the comment above `HIRE_DAY_SECONDS`, and `expired_hires`).

Standard library only, and no import of `tools`, lupa or protobuf: the site may import it. It sits outside
`gamelab/sim/` on purpose (`tools.stage_pngs.code_digest` hashes that folder, and nothing here decides a saved search
result).
"""
import json
from collections import Counter
from datetime import datetime, timezone

VERSION = 1
CASES = ("ok", "multi_team", "multi_field", "bad_units", "unowned", "expired_hire", "too_many", "bad_squares")
MARKS = {"every": "W", "some": "w", "none": ".", "errors": "!", "unplayed": "-"}
NO_FILE = "?"  # the mark of a stage with no file

FRESH_KEYS = ("uid", "state", "pack_hash", "engine_digest", "code_digest", "ults", "buff", "seeds", "forms",
              "played", "expired")
INPUT_KEYS = ("acct", "uid", "state", "login_ms", "pack_hash", "engine_digest", "code_digest", "ults", "buff", "seeds",
              "forms", "played", "expired", "played_at")
DOC_KEYS = ("version", "stage", "line", "kind", "number", "position", "group", "rule", "inputs", "status",
            "formations", "teams", "saved")
ROW_KEYS = ("id", "source", "case", "copy_wins", "copy_tries", "control")
FIT_KEYS = ("team", "squares", "pet_squares", "artifact", "artifact_level", "artifact_from", "moved", "ignored_subs",
            "exact", "hired", "hire_ends")
SCORE_KEYS = ("wins", "seeds", "damage", "ms", "errors")
BATTLE_KEYS = ("seed", "result", "damage", "ms", "secs")
SAVED_KEYS = ("verdict", "fresh")
WINNING = ("every", "some")


def copy_rate(wins, tries):
    """How often other players' copies of a formation won: wins / tries, 0.0 for no tries or None."""
    if not tries or wins is None:
        return 0.0
    return wins / tries


def _rate(row):
    return copy_rate(row.get("copy_wins"), row.get("copy_tries"))


def play_order(rows):
    """The rows in the order they are played: copy rate descending, tries descending, id as text."""
    return sorted(rows, key=lambda r: (-_rate(r), -(r.get("copy_tries") or 0), str(r["id"])))


def score(battles):
    """{"wins", "seeds", "damage", "ms", "errors"} of a formation's battles ({"result", "damage", "ms"} each). A win
    is `result == 1`; `ms` sums the won battles only; damage sums every battle (None counts 0); `errors` counts the
    host errors (`result is None`); `seeds` is the number of battles."""
    wins = ms = damage = errors = 0
    for b in battles:
        win = b["result"] == 1
        wins += win
        ms += (b["ms"] or 0) if win else 0
        damage += b["damage"] or 0
        errors += b["result"] is None
    return {"wins": wins, "seeds": len(battles), "damage": damage, "ms": ms, "errors": errors}


def row_key(row):
    """What a played row ranks by, larger is better: more wins, then less time, then more damage."""
    # the key of gamelab/sim/search_key.py (OPT-65 part 1): import it once that module is on main
    return (row["wins"], -row["ms"], row["damage"])


def _played(row):
    return row.get("case") == "ok"


def rank(rows):
    """The rows best first: the played rows (case `ok`) by `row_key` descending, then copy rate descending, then id
    as text; then the rows that were not played, by id as text."""
    played = sorted((r for r in rows if _played(r)),
                    key=lambda r: (tuple(-x for x in row_key(r)), -_rate(r), str(r["id"])))
    return played + sorted((r for r in rows if not _played(r)), key=lambda r: str(r["id"]))


def status(rows):
    """A stage's status from its scored rows: `unplayed` no played row; `errors` every battle of the played rows was
    a host error; `every` the best row won every one of its battles; `some` it won at least one; else `none`."""
    played = [r for r in rows if _played(r)]
    if not played:
        return "unplayed"
    battles = sum(r["seeds"] for r in played)
    if battles and sum(r["errors"] for r in played) == battles:
        return "errors"
    best = rank(played)[0]
    if best["wins"] >= 1:
        return "every" if best["wins"] == best["seeds"] else "some"
    return "none"


def pick(rows):
    """The formation to play: the first ranked row when it won at least one battle, else None."""
    ranked = rank(rows)
    if ranked and _played(ranked[0]) and ranked[0]["wins"] >= 1:
        return ranked[0]
    return None


def teams(row):
    """The file's `teams` for a pick: one team in the shape `tools.played --want` reads, `[]` for None. `squares` are
    the row's (hero squares, then extra-unit squares); the pet squares are not in it."""
    if row is None:
        return []
    return [{"heroes": list(row["team"]), "squares": list(row["squares"]), "artifact": row["artifact"]}]


def stage_doc(stage, line, kind, number, position, group, rule, inputs, rows, battles, saved):
    """The stage file's dict. `rows` are the per-formation dicts without the score fields; `battles` is
    {id: [{"seed", "result", "damage", "ms", "secs"}]} for the played ones. Each played row gets `score`'s fields and
    its `battles`; the rows are ranked; `status` and `teams` are set. ValueError for a played row with no battle, or
    battles of a row that is not played: a file never holds half a stage."""
    ids = {r["id"] for r in rows if _played(r)}
    if set(battles) - ids:
        raise ValueError(f"battles of {len(set(battles) - ids)} formations that are not played rows")
    out = []
    for r in rows:
        r = dict(r)
        if _played(r):
            mine = [dict(b) for b in battles.get(r["id"]) or ()]
            if not mine:
                raise ValueError("a played formation has no battle")
            for k in ("team", "squares", "pet_squares", "hired"):
                r[k] = list(r[k])
            r.update(score(mine))
            r["battles"] = mine
        out.append(r)
    out = rank(out)
    return {"version": VERSION, "stage": stage, "line": line, "kind": kind, "number": number, "position": position,
            "group": group, "rule": rule, "inputs": dict(inputs), "status": status(out), "formations": out,
            "teams": teams(pick(out)), "saved": dict(saved)}


def _whole(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _number(x):
    # ASSUMED: the host may hand damage or a time as a Lua float, so those are numbers, not integers
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _need(obj, keys, what):
    if not isinstance(obj, dict):
        raise ValueError(f"{what}: not an object")
    for k in keys:
        if k not in obj:
            raise ValueError(f"{what}: no `{k}`")


def _ints(obj, keys, what, none=False):
    for k in keys:
        if not (_whole(obj[k]) or (none and obj[k] is None)):
            raise ValueError(f"{what}: `{k}` is not an integer")


def _int_list(obj, key, what):
    if not isinstance(obj[key], (list, tuple)) or not all(_whole(x) for x in obj[key]):
        raise ValueError(f"{what}: `{key}` is not a list of integers")


def check_doc(doc):
    """`doc` when it is a version 1 stage file, else ValueError naming the first problem and no id: not an object,
    another version, a missing key, a `status` outside MARKS, a non-integer where an integer belongs, a played row
    whose `wins` exceed its `seeds`, squares fewer than heroes, a `hire_ends` with no hired hero, `formations` not
    ranked as `rank` ranks them, `teams` not equal to `teams(pick(formations))`. An artifact, an artifact level, a
    copy count and `hire_ends` may be None."""
    if not isinstance(doc, dict):
        raise ValueError("stage file: not an object")
    if not _whole(doc.get("version")) or doc["version"] != VERSION:
        raise ValueError(f"stage file: not version {VERSION}")
    _need(doc, DOC_KEYS, "stage file")
    if not isinstance(doc["status"], str) or doc["status"] not in MARKS:
        raise ValueError("stage file: `status` is not one of " + ", ".join(MARKS))
    _ints(doc, ("stage", "line", "number", "position", "group", "rule"), "stage file")
    _need(doc["inputs"], INPUT_KEYS, "inputs")
    _ints(doc["inputs"], ("login_ms",), "inputs")
    _int_list(doc["inputs"], "seeds", "inputs")
    _int_list(doc["inputs"], "expired", "inputs")
    if not isinstance(doc["inputs"]["played"], str):
        raise ValueError("inputs: `played` is not text")
    _need(doc["saved"], SAVED_KEYS, "saved")
    if not isinstance(doc["formations"], list) or not isinstance(doc["teams"], list):
        raise ValueError("stage file: `formations` or `teams` is not a list")
    for i, r in enumerate(doc["formations"], 1):
        what = f"formation {i}"
        _need(r, ROW_KEYS, what)
        _ints(r, ("copy_wins", "copy_tries"), what, none=True)
        if not _played(r):
            continue
        _need(r, FIT_KEYS + SCORE_KEYS + ("battles",), what)
        _ints(r, ("moved", "ignored_subs", "wins", "seeds", "errors"), what)
        _ints(r, ("artifact", "artifact_level", "hire_ends"), what, none=True)
        for k in ("team", "squares", "pet_squares", "hired"):
            _int_list(r, k, what)
        if r["hire_ends"] is not None and not r["hired"]:
            raise ValueError(f"{what}: `hire_ends` with no hired hero")
        if not _number(r["damage"]) or not _number(r["ms"]):
            raise ValueError(f"{what}: `damage` or `ms` is not a number")
        if r["wins"] > r["seeds"]:
            raise ValueError(f"{what}: more wins than seeds")
        if len(r["squares"]) < len(r["team"]):
            raise ValueError(f"{what}: {len(r['squares'])} squares for {len(r['team'])} heroes")
        if not isinstance(r["battles"], list):
            raise ValueError(f"{what}: `battles` is not a list")
        for b in r["battles"]:
            _need(b, BATTLE_KEYS, f"{what}, a battle")
            _ints(b, ("seed",), f"{what}, a battle")
            _ints(b, ("result",), f"{what}, a battle", none=True)
            if not all(b[k] is None or _number(b[k]) for k in ("damage", "ms", "secs")):
                raise ValueError(f"{what}, a battle: `damage`, `ms` or `secs` is not a number")
    if rank(doc["formations"]) != doc["formations"]:
        raise ValueError("stage file: `formations` are not in rank order")
    if doc["teams"] != teams(pick(doc["formations"])):
        raise ValueError("stage file: `teams` is not the pick of `formations`")
    return doc


def _as_saved(x):
    return json.loads(json.dumps(x))  # as the file holds it: a tuple is a list


def has_errors(doc):
    """Whether a battle of a played row (case `ok`) of `doc` was a host error."""
    return any(r["errors"] > 0 for r in doc["formations"] if _played(r))


def is_fresh(doc, inputs):
    """Whether `doc` was played with `inputs`: version 1, no battle with a host error (`has_errors`: such a file is
    played again) and equal `uid`, `state`, `pack_hash`, `engine_digest`, `code_digest`, `ults`, `buff`, `seeds`,
    `forms`, `played` and `expired`. `login_ms` is not compared (a login that changes nothing played keeps the
    result, as OPT-36), nor `acct` and `played_at`. A file without one of the compared keys is not fresh."""
    if not isinstance(doc, dict) or doc.get("version") != VERSION or not isinstance(doc.get("inputs"), dict):
        return False
    if has_errors(doc):
        return False
    return all(k in doc["inputs"] and doc["inputs"][k] == _as_saved(inputs[k]) for k in FRESH_KEYS)


def line_view(docs):
    """The view of one line from the docs of one login: {"position" (the stage number the account is at; None
    without docs), "marks" (one MARKS character per stage from the position upward by `number`, ending before the
    first stage with no doc), "reach_every" (leading `W`), "reach_any" (leading `W` or `w`), "first_open" (the number
    of the first stage that is not `W`, None when all are)}. Docs below the position are not in it. shortcut: docs of
    one login hold one position; were they to differ, the largest counts."""
    by_number = {d["number"]: d for d in docs}
    position = max((d["position"] for d in docs), default=None)
    marks, n = "", position
    while n in by_number:
        marks += MARKS[by_number[n]["status"]]
        n += 1
    every = len(marks) - len(marks.lstrip("W"))
    return {"position": position, "marks": marks, "reach_every": every,
            "reach_any": len(marks) - len(marks.lstrip("Ww")),
            "first_open": position + every if every < len(marks) else None}


def login_text(ms):
    """A login time in milliseconds as `YYYY-MM-DD HH:MM UTC`; `unknown` for 0 or a time that is no date."""
    if ms == 0:
        return "unknown"
    try:
        return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (OverflowError, OSError, ValueError):
        return "unknown"


def _count(x):
    return "-" if x is None else f"{x:,}"


def _stage_line(doc):
    rows = doc["formations"]
    played = [r for r in rows if _played(r)]
    every = sum(r["wins"] == r["seeds"] and r["wins"] >= 1 for r in played)
    head = f"  {doc['number']}: {every:,} of {len(rows):,} formations win every test battle; "
    if not played:
        return head + "best -; copied by others -"
    best = rows[0]
    secs = f"{best['ms'] / best['wins'] / 1000:.1f}" if doc["teams"] else "-"
    return (head + f"best {best['wins']:,} of {best['seeds']:,} in {secs} s; copied by others "
            f"{_count(best['copy_wins'])} of {_count(best['copy_tries'])}")


def report_lines(docs, verbose=False, now=None, acct=None):
    """The report's lines from checked stage docs. The docs of the largest `login_ms` are the report's; the others
    are counted as older and left out. The report loads no game, so the newest login is the newest among the files,
    and the first line names its date; a file a run of that login neither played nor kept is older. With no docs only
    the first line. `acct` names the account when there may be no doc to read it from. `verbose` adds one line per
    stage under its line. `host errors` counts the stages with a host error in any battle (`has_errors`), so such a
    stage may be counted under its result too; when there is one, the line says so and how many are of status `errors`.
    With `now` (seconds) the picks line
    also counts the picks whose `hire_ends` is below it: a hired hero's hire has ended since the run. Stage numbers
    are line-relative; no line holds a uid, a hero id, an artifact id or a Stage ID."""
    newest = max((d["inputs"]["login_ms"] for d in docs), default=None)
    mine = [d for d in docs if d["inputs"]["login_ms"] == newest]
    name = acct or (mine[0]["inputs"]["acct"] if mine else "-")
    out = [f"ladder of {name}: stages checked with the newest login a run has seen"
           f" ({'-' if newest is None else login_text(newest)}): {len(mine):,} of {len(docs):,}"
           f" (older files left out: {len(docs) - len(mine):,})"]
    if not mine:
        return out
    c = Counter(d["status"] for d in mine)
    won = c["every"] + c["some"]
    failed = sum(has_errors(d) for d in mine)
    where = f" (stages with one in any battle; in every battle: {c['errors']:,})" if failed else ""
    out.append(f"stages with a winning record formation: {won:,} of {len(mine):,} (every test battle: {c['every']:,};"
               f" some: {c['some']:,}; none: {c['none']:,}; host errors: {failed:,}{where}; no formation fits:"
               f" {c['unplayed']:,})")
    for line in sorted({d["line"] for d in mine}):
        of_line = sorted((d for d in mine if d["line"] == line), key=lambda d: d["number"])
        v = line_view(of_line)
        first = "-" if v["first_open"] is None else v["first_open"]
        out.append(f"  {of_line[0]['kind']}: from stage {v['position']}, reach {v['reach_every']:,} stages winning"
                   f" every test battle ({v['reach_any']:,} with at least one win); first stage without one: {first};"
                   f" {v['marks'] or 'no result at that stage'}")
        if verbose:
            out += [_stage_line(d) for d in of_line]
    no_winner = [d for d in mine if d["saved"]["verdict"] == "no winner"]
    winner = [d for d in mine if d["saved"]["verdict"] == "won"]
    out.append(f"saved \"no winner\" verdicts that a record formation beats:"
               f" {sum(d['status'] in WINNING for d in no_winner):,} of {len(no_winner):,}; saved winners where no"
               f" record formation wins: {sum(d['status'] not in WINNING for d in winner):,} of {len(winner):,}")
    picks = [d["formations"][0] for d in mine if d["teams"]]
    ended = "" if now is None else (
        f" (hire ended since the run: {sum(r['hire_ends'] is not None and r['hire_ends'] < now for r in picks):,})")
    out.append(f"picks that are not exact copies: {sum(not r['exact'] for r in picks):,} of {len(picks):,};"
               f" picks with a hired hero: {sum(bool(r['hired']) for r in picks):,} of {len(picks):,}{ended}")
    seeds = " or ".join(f"{n:,}" for n in sorted({len(d["inputs"]["seeds"]) for d in mine}))
    out.append("copied teams, not searched: heroes and squares are the record owner's; the owner's hero builds, pets"
               f" and artifact level are not the account's; a test battle is one of {seeds} seeds, not the game's seed")
    return out
