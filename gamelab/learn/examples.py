"""The example row: one team another player (or the account) played against a boss, its check and its reader (OPT-53
step 9).

Why: the Dream Realm climb starts from good teams. The collected ones are read from pictures into JSON lines in the
work folder, and `dream_climb` reads them back. The rows are game data: they are written outside the repository only,
and a row holds no key but `KEYS`, so no player name can ride in.

`units` is the shape `tools.modes.hunt_share_spec` reads (READ IN CODE, tools/modes.py): [[kind, id, square, superior],
...], `kind` "hero" (superior null) or "sub" (superior: a hero id of the row). A row may hold fewer than five heroes;
the picture reader decides which boards become rows. No square number has an upper bound here: the squares are the
game's and are read at run time by their users.

Pure except `read` and `write`.
"""
import datetime
import json
import re
from pathlib import Path

from gamelab import paths

KEYS = ("mode", "boss", "boss_units", "phase", "date", "picture", "board", "units", "artifact", "whose")
PHASES = ("endless", "pre-endless")
MAX_HEROES = 5


def _int(v, low=None):
    return isinstance(v, int) and not isinstance(v, bool) and (low is None or v >= low)


def validate(row):
    """Return `row`, or raise ValueError saying what is wrong with it."""
    if not isinstance(row, dict):
        raise ValueError("not an object")
    for k in row:
        if k not in KEYS:
            raise ValueError(f"unknown key {k!r}")
    for k in KEYS:
        if k not in row:
            raise ValueError(f"missing key {k!r}")
    if row["mode"] != "dream-realm":
        raise ValueError("mode is not dream-realm")
    if not isinstance(row["boss"], str) or not row["boss"]:
        raise ValueError("boss is not a text")
    ids = row["boss_units"]
    if not isinstance(ids, list) or not ids or not all(_int(i) for i in ids):
        raise ValueError("boss_units is not a list of ids")
    if row["phase"] not in PHASES:
        raise ValueError(f"phase is not one of {', '.join(PHASES)}")
    date = row["date"]
    try:
        if not isinstance(date, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d", date):
            raise ValueError
        datetime.date.fromisoformat(date)
    except ValueError:
        raise ValueError("date is not a YYYY-MM-DD date") from None
    picture = row["picture"]
    if not isinstance(picture, str) or not picture or "/" in picture or "\\" in picture:
        raise ValueError("picture is not a file name")
    if not _int(row["board"], 1):
        raise ValueError("board is not a number from 1")
    if not _int(row["artifact"], 0):
        raise ValueError("artifact is not an id or 0")
    whose = row["whose"]
    if not isinstance(whose, str) or not (whose == "other" or (whose.startswith("own:") and len(whose) > 4)):
        raise ValueError("whose is not other or own:<account>")
    _units(row["units"])
    return row


def _units(units):
    if not isinstance(units, list):
        raise ValueError("units is not a list")
    heroes, squares = [], set()
    for u in units:
        if not isinstance(u, list) or len(u) != 4 or u[0] not in ("hero", "sub"):
            raise ValueError("a unit is not [hero|sub, id, square, superior]")
        kind, uid, square, superior = u
        if not _int(uid):
            raise ValueError("a unit id is not a whole number")
        if not _int(square, 1):
            raise ValueError("a square is not a whole number from 1")
        if square in squares:
            raise ValueError("two units on one square")
        squares.add(square)
        if kind == "hero":
            if superior is not None:
                raise ValueError("a hero has a superior")
            if uid in heroes:
                raise ValueError("a hero is in the team twice")
            heroes.append(uid)
    if not 1 <= len(heroes) <= MAX_HEROES:
        raise ValueError(f"a team holds 1 to {MAX_HEROES} heroes, not {len(heroes)}")
    if any(u[0] == "sub" and (not _int(u[3]) or u[3] not in heroes) for u in units):
        raise ValueError("a sub's superior is not a hero of the row")


def _check_new(row, seen):
    validate(row)
    key = (row["picture"], row["board"])
    if key in seen:
        raise ValueError(f"board {row['board']} of one picture is there twice")
    seen.add(key)


def read(path):
    """The rows of a JSON-lines file, in file order (blank lines are passed over). ValueError names the line."""
    name = Path(path).name
    try:
        data = Path(path).read_bytes()
    except OSError as e:
        raise ValueError(f"{name}: cannot be read ({e.strerror})") from None
    rows, seen = [], set()
    for n, line in enumerate(data.removeprefix(b"\xef\xbb\xbf").split(b"\n"), 1):
        if not line.strip():
            continue
        try:
            try:
                row = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
                raise ValueError("not a line of UTF-8 JSON") from None
            _check_new(row, seen)
        except ValueError as e:
            raise ValueError(f"{name}, line {n}: {e}") from None
        rows.append(row)
    return rows


def write(path, rows):
    """Write `rows` sorted by boss, date, picture and board, outside the repository; the same rows give the same bytes."""
    path = paths.ensure_outside_repo(path)
    seen = set()
    for row in rows:
        _check_new(row, seen)
    ordered = sorted(rows, key=lambda r: (r["boss"], r["date"], r["picture"], r["board"]))
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.writelines(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in ordered)


def for_unit(rows, unit):
    """The rows of the newest date whose `boss_units` hold `unit`, in picture and board order; [] with none."""
    mine = [r for r in rows if unit in r["boss_units"]]
    newest = max((r["date"] for r in mine), default=None)
    return sorted((r for r in mine if r["date"] == newest), key=lambda r: (r["picture"], r["board"]))


def entry(row):
    """The row as a shared entry of one team (`tools.modes.hunt_share_spec`)."""
    return {"units": [[1, [list(u) for u in row["units"]]]], "artifacts": [row["artifact"]], "pos": row["board"],
            "param": 0, "damage": 0, "std_lv": None}
