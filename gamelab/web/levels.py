"""WEB-10 step 1: the hero records a saved team was simulated with, read from the history store without protobuf.

Why: the stage board shows each hero's level and quality frame. The newest login's values are not the ones an older team
was played with, so the board needs the records the engine was played with. A stored battle names them in
`battles.hero_blobs`: a JSON list of sha256 keys into `blobs`, each the `msg.Hero` bytes that `tools.lineup` played
(READ IN CODE tools/lineup.py 1107, 1134; tools/history.py `_blob`). The site server must not load lupa, PIL,
`gamelab.sim.host`, `tools.lineup` or protobuf (a test holds it), so the bytes are read with `gamelab.wire` and the
field numbers, which the build reads from the pack's schema through `field_numbers` and stores.

MEASURED: schema-less decode equals protobuf's on all nine fields: 103 of 103 stored hero blobs.

Decoding follows protobuf's rules for the cases that matter here: a missing field is 0, `False` or `[]`; a repeated
occurrence of a singular field gives the last; a known number with another wire type is skipped like an unknown field;
a scalar is the low 32 bits; a flag is true for any non-zero varint; charms may be packed or unpacked, or both.

Step 2 adds the login list and the resolver. `tools.web account` stores every login of the account in meta key
`account_levels` (`doc`, JSON; no uid), and `team` answers which records a saved team was simulated with, by four
sources in order: `battle` (the stored battle's hero records), `login` (the login its result file names, found by server
time), `captures` (a file with no `account` key: the logins in the folders it lists, when they all hold the same record
for each hero of the team), `newest` (the newest login, with the reason). A file that
names its login resolves by that name only: the newest login in the listed folders can be another one. A listed folder
can be an absolute or a relative path of either system, so its name is the last component split on `/` and `\\`.
`team` reads result files from disk and never raises on what they hold. `shown` is the number after "Lvl.": the card's
own `tools.formation_card.display_level` (READ IN CODE tools/formation_card.py: `HeroIcon._setLevel`), with the season
level counted as 0 under a rule without season growth, because the engine plays it so (MEASURED:
season level 0 for every unit under rule 5; that the game's own screen agrees is ASSUMED).
"""
import json
import sqlite3
from datetime import datetime, timezone

from gamelab import wire
from tools.formation_card import display_level

SCALARS = ("tid", "level", "epLevel", "quality", "exclusiveLevel", "skinID")
FLAGS = ("exclusiveActivated", "hasGloryWing")
LISTS = ("gemIDs",)
FIELDS = SCALARS + FLAGS + LISTS

# FieldDescriptor.TYPE_* values of the protobuf library (stable wire-level constants, so no import of it here).
_TYPE_INT64, _TYPE_UINT64, _TYPE_INT32, _TYPE_BOOL, _TYPE_UINT32 = 3, 4, 5, 8, 13
_VARINT_TYPES = (_TYPE_INT64, _TYPE_UINT64, _TYPE_INT32, _TYPE_UINT32)
_LABEL_REPEATED = 3
_MASK = 0xFFFFFFFF


class LevelsError(ValueError):
    pass


def _repeated(field):
    flag = getattr(field, "is_repeated", None)
    return bool(flag) if flag is not None else getattr(field, "label", None) == _LABEL_REPEATED


def field_numbers(descriptor):
    """`{name: number}` of every name in `FIELDS` from a protobuf message descriptor (`fields_by_name`). Scalars must be
    singular plain varints, flags singular bools, `gemIDs` repeated plain varints; else `LevelsError` naming the field."""
    out = {}
    for name in FIELDS:
        field = descriptor.fields_by_name.get(name)
        if field is None:
            raise LevelsError(f"message has no field {name}")
        repeated, kind = _repeated(field), getattr(field, "type", None)
        if name in LISTS:
            ok = repeated and kind in _VARINT_TYPES
        elif name in FLAGS:
            ok = not repeated and kind == _TYPE_BOOL
        else:
            ok = not repeated and kind in _VARINT_TYPES
        if not ok:
            raise LevelsError(f"field {name} has an unexpected type or label")
        out[name] = int(field.number)
    return out


def hero_record(blob, numbers):
    """The nine fields of one `msg.Hero` as a dict: integers, `bool` flags, `gemIDs` as a list. `numbers` is the result of
    `field_numbers`. Raises `LevelsError` for malformed bytes or a `numbers` that lacks a name."""
    try:
        by_number = {numbers[name]: name for name in FIELDS}
    except KeyError as e:
        raise LevelsError(f"numbers has no field {e.args[0]}") from None
    rec = {name: 0 for name in SCALARS}
    rec.update({name: False for name in FLAGS})
    rec["gemIDs"] = []
    try:
        for num, wt, value in wire.iter_fields(blob):
            name = by_number.get(num)
            if name is None:
                continue
            if name in LISTS:
                if wt == wire.VARINT:
                    rec[name].append(value & _MASK)
                elif wt == wire.LEN:
                    pos = 0
                    while pos < len(value):
                        item, pos = wire.read_varint(value, pos)
                        rec[name].append(item & _MASK)
            elif wt == wire.VARINT:
                rec[name] = value != 0 if name in FLAGS else value & _MASK
    except wire.WireError as e:
        raise LevelsError(f"bad hero record: {e}") from None
    return rec


def stored_blobs(db, battle_key):
    """The hero record bytes a stored battle names, in the order of its `hero_blobs`, or None when there is no such battle,
    the list is missing or malformed, a blob is missing, or the store has no such table. `db` is a sqlite3 connection."""
    if battle_key is None:
        return None
    try:
        row = db.execute("SELECT hero_blobs FROM battles WHERE battle_key = ?", (battle_key,)).fetchone()
        if not row or row[0] is None:
            return None
        try:
            keys = json.loads(row[0])
        except (TypeError, ValueError):
            return None
        if not isinstance(keys, list):
            return None
        out = []
        for sha in keys:
            if not isinstance(sha, str):
                return None
            got = db.execute("SELECT data FROM blobs WHERE sha256 = ?", (sha,)).fetchone()
            if got is None or got[0] is None:
                return None
            out.append(bytes(got[0]))
        return out
    except sqlite3.Error:
        return None


LEVELS_VERSION = 1
KEY = "account_levels"


def _int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def doc(logins, numbers, use_ep):
    """The JSON-able login list. `logins` is `[(ms, folder name, {tid: record})]`, each record as `hero_record` returns it;
    `numbers` the `field_numbers` result; `use_ep` `{rule: bool}`. Logins are sorted by time then input order, and
    identical rosters are stored once. An empty list raises `LevelsError`."""
    logins = list(logins)
    if not logins:
        raise LevelsError("no logins")
    order = sorted(range(len(logins)), key=lambda i: (logins[i][0], i))
    rosters, index, rows = [], {}, []
    for i in order:
        ms, folder, roster = logins[i]
        flat = {str(tid): {n: (list(rec[n]) if n in LISTS else rec[n]) for n in FIELDS} for tid, rec in roster.items()}
        key = json.dumps(flat, sort_keys=True)
        if key not in index:
            index[key] = len(rosters)
            rosters.append(flat)
        rows.append({"ms": ms, "folder": folder, "roster": index[key]})
    return {"version": LEVELS_VERSION, "fields": {n: int(numbers[n]) for n in FIELDS},
            "use_ep": {str(rule): bool(flag) for rule, flag in use_ep.items()}, "rosters": rosters, "logins": rows}


class Levels:
    """The stored login list: `numbers`, `use_ep` (`{int: bool}`), `logins` (`[(ms, folder, {tid: record})]`, oldest
    first) and `newest` (`{tid: record}` of the last login). Raises `LevelsError` when `doc` is not a version-1 document."""

    def __init__(self, doc):
        try:
            if doc["version"] != LEVELS_VERSION:
                raise LevelsError("another version")
            self.numbers = {n: int(doc["fields"][n]) for n in FIELDS}
            self.use_ep = {int(rule): bool(flag) for rule, flag in doc["use_ep"].items()}
            rosters = [{int(tid): self._record(rec) for tid, rec in roster.items()} for roster in doc["rosters"]]
            self.logins = [(row["ms"], row["folder"], rosters[row["roster"]]) for row in doc["logins"]]
            if not all(_int(ms) and isinstance(folder, str) for ms, folder, _roster in self.logins):
                raise LevelsError("a login time that is not an integer or a folder that is not a string")
        except LevelsError:
            raise
        except (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError, RecursionError) as e:
            raise LevelsError(f"bad login list: {e.__class__.__name__}") from None
        if not self.logins:
            raise LevelsError("no logins")
        self.newest = self.logins[-1][2]

    @staticmethod
    def _record(rec):
        if not all(n in rec for n in FIELDS):
            raise LevelsError("a record lacks a field")
        if not all(_int(rec[n]) for n in SCALARS) or not all(_int(g) for g in rec["gemIDs"]):
            raise LevelsError("a record value that is not an integer")
        return {n: (bool(rec[n]) if n in FLAGS else list(rec[n]) if n in LISTS else rec[n]) for n in FIELDS}


def load(db):
    """`Levels` from meta key `account_levels` of the site cache, or None when the key is missing or unusable."""
    try:
        row = db.execute("SELECT value FROM meta WHERE key = ?", (KEY,)).fetchone()
        if not row or not row[0]:
            return None
        return Levels(json.loads(row[0]))
    except (sqlite3.Error, TypeError, ValueError, OverflowError, RecursionError):  # LevelsError is a ValueError
        return None


def ms_text(ms):
    """`YYYY-MM-DD HH:MM UTC` for a server time in milliseconds, or `unknown`."""
    if not _int(ms) or ms < 0:
        return "unknown"
    try:
        return datetime.fromtimestamp(ms // 1000, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (OverflowError, OSError, ValueError):
        return "unknown"


def _folder_names(captures):
    names = set()
    if isinstance(captures, (list, tuple)):
        for c in captures:
            if isinstance(c, str):
                part = c.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
                if part:
                    names.add(part)
    return names


def _result(source, login_ms, logins, why, heroes, what_if=False):
    return {"source": source, "login_ms": login_ms, "logins": logins, "why": why, "heroes": heroes, "what_if": what_if}


def _from_blobs(lv, blobs, order):
    if not isinstance(blobs, (list, tuple)) or not blobs:
        return None
    by_tid = {}
    try:
        for blob in blobs:
            rec = hero_record(blob, lv.numbers)
            if rec["tid"] in by_tid:
                return None
            by_tid[rec["tid"]] = rec
    except (LevelsError, TypeError):
        return None
    if any(t not in by_tid for t in order):
        return None
    return {t: by_tid[t] for t in order}


def team(lv, inputs, order, blobs=None):
    """Which hero records a saved team was simulated with: `{"source", "login_ms", "logins", "why", "heroes"}`.
    `source` is battle, login, captures, newest, or None (no login list or no heroes). `heroes` is `{tid: record}` and
    holds only heroes with a record, never a default. `logins` is how many logins the values come from (battle 0).
    `why` says, for `newest`, why the team's own records are not held. `what_if` is true when the file has a non-empty
    `what_if`: the records of a `battle` are then the login's roster with upgrades applied. Never raises on what `inputs`
    holds."""
    order = [t for t in order] if isinstance(order, (list, tuple)) else []
    if lv is None:
        return _result(None, None, 0, "no login list", {})
    if not order:
        return _result(None, None, 0, "no heroes", {})
    if not isinstance(inputs, dict):
        inputs = {}
    what_if = bool(inputs.get("what_if"))
    account = inputs.get("account") if "account" in inputs else None
    named = account.get("login_ms") if isinstance(account, dict) else None
    got = _from_blobs(lv, blobs, order)
    if got is not None:
        return _result("battle", named if _int(named) else None, 0, "", got, what_if)

    def newest(why):
        ms = lv.logins[-1][0]
        return _result("newest", ms, 1, why, {t: lv.newest[t] for t in order if t in lv.newest}, what_if)

    if inputs.get("what_if"):
        return newest("the team was played with a what-if and no stored battle holds its records")
    if "account" in inputs:
        if not isinstance(account, dict) or not _int(named):
            return newest("the result file names no usable login time")
        for ms, _folder, roster in reversed(lv.logins):
            if ms == named:
                return _result("login", ms, 1, "", {t: roster[t] for t in order if t in roster}, what_if)
        return newest("the login the result file names is not in the login list")
    names = _folder_names(inputs.get("captures"))
    if not names:
        return newest("the result file lists no capture folders")
    found = [(ms, roster) for ms, folder, roster in lv.logins if folder in names]
    if not found:
        return newest("no login of the account is in the capture folders the result file lists")
    if names - {folder for _ms, folder, _roster in lv.logins}:
        return newest("a capture folder the result file lists has no login of the account in the login list")
    for t in order:
        recs = [roster.get(t) for _ms, roster in found]
        if any(r is None for r in recs):
            return newest("a hero of the team is not in every login of the listed capture folders")
        if any(r != recs[0] for r in recs):
            return newest("the logins of the listed capture folders differ for a hero of the team")
    best = max(found, key=lambda f: f[0])
    return _result("captures", best[0], len(found), "", {t: best[1][t] for t in order}, what_if)


def shown(record, rule, lv, level_base):
    """The number after "Lvl.", or None when the level base is falsy, the rule has no season-growth flag or there is no
    record. The card's `display_level`, with the season level counted as 0 when the rule has no season growth."""
    if not level_base or record is None or lv is None or rule not in lv.use_ep:
        return None
    ep = record["epLevel"] if lv.use_ep[rule] else 0
    return display_level(record["level"], ep, level_base)
