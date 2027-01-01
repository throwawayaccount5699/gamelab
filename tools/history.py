"""Battle history store: hashing, the spool writer, the SQLite store and the merge (OPT-21,
NOTES/docs/sim/history-plan.md).

Why: every battle `tools.lineup` plays is a labelled example (a team, a stage, a win or a loss) for the model that
will later rank candidates. Workers cannot share a SQLite file, so each process appends JSON lines to its own spool
file and `Store.merge_file` folds them into `<dir>/battles.db` (schema version 1, `PRAGMA user_version`; another
version raises, move the file aside). This module holds the pieces that must not change once rows
exist: how a battle is hashed, and what a spool line looks like. Imports only the standard library and
`gamelab.paths`; never `tools.lineup` or `gamelab.sim.host` at module top.

Hashes (all sha256 hex, `canon` is the JSON of sorted keys and no spaces, bytes as `{"$b": hex}`):

    input_hash = sha(len(data) as 8 bytes big-endian + data + canon([round_input, ults]))
    battle_key = sha(canon([input_hash, pack_hash, engine_digest]))
    engine_digest = first 16 hex of sha(host.py and rng.py, then the lupa and protobuf versions)

Spool file `<dir>/spool/<run_id>-<pid>.jsonl`, one JSON object per line, flushed per line:

    {"k":"blob","sha":...,"kind":...,"hex":...}        first time this Spool object sees that sha
    {"k":"battle","source":...,<row fields>}           plus "record_id" when Spool.record_id is set (OPT-22)
    {"k":"run","run_id":...,<runs columns>}            written by the run's parent (step 4); the file's own
                                                       run_id is the file name, the line may repeat it

A `run` line carries the `runs` columns tool, argv, pid, host, machine (written before OPT-25, a random value per process on macOS, NULL since and never read), started_at, finished_at, uid, account_state, login_ms,
template_hash, captures_digest, pack_hash, engine_digest, code_digest, ults, buff, options, seed_list, stages; lists
and dicts are stored as canon JSON, missing ones as NULL. `stages` maps str(stage) to its line text; a battle's
sighting takes `line` from it. Merge: `run_id` and `pid` come from the file name, `seq` is the line number. A battle
whose run row is missing raises LookupError and the file stays. A last line that is not complete JSON is counted as
`truncated`, any other unreadable or unknown line as `bad_lines`. The first row of a battle key stays; the same key
with another `(result, damage, battle_secs)` goes to `conflicts` (error text is not compared).

Runs (step 4): `start_run` writes `<dir>/spool/<run_id>-0.jsonl` with the one `run` line (the run's parent
process; workers write `<run_id>-<pid>.jsonl` through `Run.log`), `Run.finish` merges every spool file of the run
(`-0` first) and sets `runs.finished_at`. `finished_at` means the tool's work completed (OPT-38): a `finish` that
runs while an exception unwinds (the callers call it in `finally:`) merges the same files but leaves it NULL, the
state a sweep gives a killed run, and in spool-only mode appends no `finish` line. It reads the exception from
`sys.exc_info()` inside `finish`: an exception counts when it was not already being handled when the `Run` was
created (CPython, MEASURED on 3.11 and 3.12, held by `InterruptedRunTests`). Limits (MEASURED on 3.9, 3.11, 3.12): a run
created inside `except E as e:` whose body re-raises that same exception, a caller that swallows the exception before its
`finally:`, and `finish()` from another thread are recorded finished; `sys.exit(0)` after the work is done, and a finish
inside an `except` within the `finally`, are recorded unfinished. No current caller does any of these. It is not a flag at the call sites
because `tools/lineup.py`, `tools/share_image.py` and `tools/records.py` are in the result keys, so editing them
re-keys every saved stage result. `sweep` merges the files of runs whose parent is gone and leaves live runs alone. A run's liveness is
its lock file `<dir>/spool/<run_id>.lock` (OPT-25): `start_run` takes an exclusive `fcntl.flock` on it before it
writes the header, and the run's parent holds it until `Run.finish` merges (the file is removed then) or `release`.
Held by a process means live, present and free means dead (the holder exited or was killed, even if its pid is
reused). A forked child closes its copies of the descriptors, so it cannot keep the lock. With no lock file, or no
`fcntl` or a `flock` error, the run is lockless: live only when its header's `host` is this host and
`os.kill(pid, 0)` finds the process (a run from before OPT-25, or a platform without `flock`; another host's run is
merged, since its liveness cannot be known). On Linux the header's `process` (boot id, start ticks, PID and time
namespace; not a `runs` column) tells the run's own process from a later one with its number, which means dead; a header
without it is dead only when the process began over a day after `started_at` (`_reused`). A sweep that cannot show that it
is in the writer's namespaces cannot tell, and in another PID namespace the number says nothing: the run is live until the
machine restarts (`_elsewhere`). Where nothing of this can be told, the number decides alone. A lockless header of this host that names process 1 or lower is damaged: the
sweep names the run in a warning, counts it, leaves its files alone and goes on with the others.
A lockless run whose process has exited but has not been reaped still counts as live until it is (OPT-40): its
spool waits, nothing is lost.
A merged run's lock file is removed, and
so is a stale `<hex>.lock` that has no spool files and is free.
A run whose battles must be confirmed first (`start_run(..., unconfirmed=True)`: a search on LuaJIT, SIM-23) spools below
`<dir>/unconfirmed/<run_id>/`, which no merge reads. `Run.confirmed` moves its files to the spool; however else the run ends, `finish`,
or after a kill the next sweep, deletes them. When not all files of a confirmed run could be moved, `finish` says how many
battles are missing and leaves `finished_at` NULL. A spool file with neither a header line nor a `runs` row is an orphan, counted and kept. The history
folder is `history_dir`: the argument, else `GAMELAB_HISTORY_DIR`, else (command line only) `<work>/history`. `stats`
prints counts only (no uid, no hero IDs). A win is `result == 1`, a host error is `result IS NULL`, any other result
is a loss (READ IN CODE tools/lineup.py `_rank`: `res == 1` counts a win, "a host error counts as a loss").
`started_at` is metadata: the wall clock is never read by the engine. A run stored as finished that was in fact
interrupted is corrected with `python -m tools.history mark-unfinished RUN_ID ...` (OPT-38), which clears its
`finished_at` and nothing else.

Backfill (step 7): `backfill(store, dirs)` reads the old saved results (`lineup/*.json` written by
`tools.lineup --json`, key `stages`) into `past_results`: per stage one `ranking` row per ranking entry, one `placed`
row per placed entry (`ord` = the order, `slots` when the entry has them) and one `artifact` row per entry of each
artifacts ranking (`ord` = the order the artifacts were tried on). Group, rule and line come from the stage, the
template and pack hashes from `inputs` (NULL when absent). `work` is the resolved folder and `file` the file name; a
file already in `past_files` (`work`, `file`, row count; checked inside the insert transaction) is skipped, so a
second or a concurrent run inserts nothing. A file with no `stages` (a flip-only result) or
with unreadable JSON is counted and skipped. These rows are team candidates only: they are not battles, `battles`
never gains a row, and they carry no uid. Default folders: `lineup/` under the base work folder, the hot-update
work folder and `GAMELAB_WORK_DIR`, those that exist. The table is created `IF NOT EXISTS` on every open, so a version 1 store from the earlier steps gains it.

Compare: `python -m tools.history compare OTHER` counts, per table, the rows that only this store or only OTHER holds, and
the shared battles with another outcome, after SQLite's own check of both files; it writes to neither (`compare`).

Battle row fields: stage, site, group, rule, seed, ults, uid, state, buff_id, buff_level, artifact_id,
artifact_level, artifact_swap, heroes, units ([[kind, tid, square]], kind hero|sub|pet), hero_blobs, data_blob,
team_blob, input_hash, result, damage, battle_secs, error.
"""
import argparse
import hashlib
import importlib.metadata
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows: no flock, sweep falls back to host and pid
    fcntl = None

from gamelab import luajit
from gamelab.paths import REPO_ROOT, WORK_DIR_NAME, ensure_outside_repo, hotupdate_work_dir, main_checkout, work_dir

ENGINE_FILES = ("gamelab/sim/host.py", "gamelab/sim/rng.py")


def _default(o):
    if isinstance(o, (bytes, bytearray)):
        return {"$b": bytes(o).hex()}
    raise TypeError(f"cannot canonicalise {type(o).__name__}")


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=_default)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def input_hash(data_bytes, round_input, ults):
    return sha(len(data_bytes).to_bytes(8, "big") + data_bytes + canon([round_input, ults]).encode())


def battle_key(input_hash, pack_hash, engine_digest):
    return sha(canon([input_hash, pack_hash, engine_digest]).encode())


def engine_digest(root=REPO_ROOT):
    h = hashlib.sha256()
    for rel in ENGINE_FILES:
        h.update(rel.encode() + b"\0" + (Path(root) / rel).read_bytes() + b"\0")
    try:
        ver = importlib.metadata.version("lupa")
    except importlib.metadata.PackageNotFoundError:
        ver = ""
    h.update(b"lupa " + ver.encode())
    try:  # host.lua_shape turns the messages into Lua tables through protobuf's json_format
        pb = importlib.metadata.version("protobuf")
    except importlib.metadata.PackageNotFoundError:
        pb = ""
    h.update(b"\0protobuf " + pb.encode() + luajit.digest())
    return h.hexdigest()[:16]


class Spool:
    def __init__(self, dir, run_id, source="optimizer"):
        if not re.fullmatch(r"[0-9a-f]+", str(run_id)):
            raise ValueError(f"run_id must be lowercase hex: {run_id!r}")
        base = ensure_outside_repo(dir)
        self.source = source
        self.record_id = None
        self._seen = set()
        spool = base / "spool"
        spool.mkdir(parents=True, exist_ok=True)
        self.path = spool / f"{run_id}-{os.getpid()}.jsonl"
        self._f = open(self.path, "a", encoding="utf-8", newline="\n", buffering=1)

    def _write(self, obj):
        if self._f is None:
            raise ValueError("spool is closed")
        self._f.write(canon(obj) + "\n")

    def blob(self, kind, data):
        s = sha(data)
        if s not in self._seen:
            self._write({"k": "blob", "sha": s, "kind": kind, "hex": bytes(data).hex()})
            self._seen.add(s)
        return s

    def battle(self, row):
        line = {"k": "battle", "source": self.source}
        if self.record_id is not None and "record_id" not in row:
            line["record_id"] = self.record_id
        self._write({**line, **row})

    def close(self):
        if self._f is not None:
            self._f.close()
            self._f = None


SCHEMA_VERSION = 1

RUN_COLS = ("tool", "argv", "pid", "host", "machine", "started_at", "finished_at", "uid", "account_state", "login_ms",
            "template_hash", "captures_digest", "pack_hash", "engine_digest", "code_digest", "ults", "buff",
            "options", "seed_list", "stages")
_RUN_JSON = ("argv", "ults", "buff", "options", "seed_list", "stages")
# row field -> column, where they differ
_BATTLE_COLS = (("group", "grp"), ("rule", "rule"), ("seed", "seed"), ("ults", "ults"), ("buff_id", "buff_id"),
                ("buff_level", "buff_level"), ("uid", "uid"), ("state", "account_state"),
                ("artifact_id", "artifact_id"), ("artifact_level", "artifact_level"),
                ("artifact_swap", "artifact_swap"), ("units", "units"), ("hero_blobs", "hero_blobs"),
                ("data_blob", "data_blob"), ("team_blob", "team_blob"), ("result", "result"),
                ("damage", "damage"), ("battle_secs", "battle_secs"), ("error", "error"))
_BATTLE_JSON = ("ults", "units", "hero_blobs")

_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, {", ".join(RUN_COLS)},
  spooled INTEGER NOT NULL DEFAULT 0, inserted INTEGER NOT NULL DEFAULT 0,
  duplicates INTEGER NOT NULL DEFAULT 0, conflicts INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS battles (
  battle_key TEXT PRIMARY KEY, input_hash, pack_hash, engine_digest, grp, rule, seed, ults, buff_id, buff_level,
  uid, account_state, artifact_id, artifact_level, artifact_swap, team_key, units, hero_blobs, data_blob,
  team_blob, result, damage, battle_secs, error);
CREATE INDEX IF NOT EXISTS battles_by_uid ON battles (uid, grp, rule, result);
CREATE TRIGGER IF NOT EXISTS battles_no_update BEFORE UPDATE ON battles
  BEGIN SELECT RAISE(ABORT, 'battles is insert-only'); END;
CREATE TRIGGER IF NOT EXISTS battles_no_delete BEFORE DELETE ON battles
  BEGIN SELECT RAISE(ABORT, 'battles is insert-only'); END;
CREATE TABLE IF NOT EXISTS sightings (
  battle_key, run_id, pid, seq, source, site, stage, line, record_id, UNIQUE (run_id, pid, seq));
CREATE INDEX IF NOT EXISTS sightings_by_stage ON sightings (stage, source);
CREATE TABLE IF NOT EXISTS blobs (sha256 TEXT PRIMARY KEY, kind, data BLOB);
CREATE TABLE IF NOT EXISTS conflicts (
  battle_key, run_id, pid, seq, result, damage, battle_secs, error, UNIQUE (run_id, pid, seq));
CREATE TABLE IF NOT EXISTS past_results (
  file, work, stage, grp, rule, line, kind, team, team_key, ord, slots, artifact, level, wins, seeds, damage_sum,
  template_hash, pack_hash);
CREATE TABLE IF NOT EXISTS past_files (work, file, rows, PRIMARY KEY (work, file));
CREATE INDEX IF NOT EXISTS past_results_by_stage ON past_results (stage, kind);
"""


def _j(v):
    return None if v is None else canon(v)


class Store:
    """`<dir>/battles.db`, opened once per process; use as a context manager."""

    def __init__(self, dir):
        base = ensure_outside_repo(dir)
        base.mkdir(parents=True, exist_ok=True)
        self.path = base / "battles.db"
        self.db = sqlite3.connect(self.path, timeout=60, isolation_level=None)
        try:
            ver = self.db.execute("PRAGMA user_version").fetchone()[0]
            if ver not in (0, SCHEMA_VERSION):
                raise RuntimeError(f"{self.path} has schema version {ver}, this code reads {SCHEMA_VERSION}: "
                                   f"move the file aside")
            self.db.executescript(_SCHEMA)  # every statement is IF NOT EXISTS: older stores gain new tables
            if "machine" not in {r[1] for r in self.db.execute("PRAGMA table_info(runs)")}:
                self.db.execute("ALTER TABLE runs ADD COLUMN machine")
            if ver == 0:
                self.db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        except BaseException:
            self.db.close()
            raise

    def close(self):
        if self.db is not None:
            self.db.close()
            self.db = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def merge_file(self, path):
        """Fold one spool file into the store in one transaction, then delete it. Returns the counts dict."""
        path = Path(path)
        run_id, _, pid = path.stem.rpartition("-")
        pid = int(pid)
        cnt = {"spooled": 0, "inserted": 0, "duplicates": 0, "conflicts": 0, "already": 0, "truncated": 0,
               "bad_lines": 0, "gone": 0, "by_site": {}}
        db = self.db
        db.execute("BEGIN IMMEDIATE")  # first the lock, then the file: a concurrent sweep may have merged it
        try:
            try:
                raw = path.read_bytes().split(b"\n")
            except FileNotFoundError:
                db.execute("ROLLBACK")
                cnt["gone"] = 1
                return cnt
            lines = [(i + 1, x) for i, x in enumerate(raw) if x.strip()]
            for n, (seq, text) in enumerate(lines):
                try:
                    rec = json.loads(text.decode("utf-8"))
                    if not isinstance(rec, dict) or rec.get("k") not in ("run", "blob", "battle", "finish"):
                        raise ValueError("unknown line")
                except ValueError:  # includes UnicodeDecodeError and JSONDecodeError
                    cnt["truncated" if n == len(lines) - 1 else "bad_lines"] += 1
                    continue
                try:
                    self._line(rec, run_id, pid, seq, cnt)
                except (KeyError, TypeError, AttributeError):
                    cnt["bad_lines"] += 1
            db.execute("UPDATE runs SET spooled=spooled+?, inserted=inserted+?, duplicates=duplicates+?, "
                       "conflicts=conflicts+? WHERE run_id=?",
                       (cnt["spooled"], cnt["inserted"], cnt["duplicates"], cnt["conflicts"], run_id))
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        path.unlink(missing_ok=True)
        return cnt

    def _line(self, rec, run_id, pid, seq, cnt):
        db, k = self.db, rec["k"]
        if k == "blob":
            db.execute("INSERT OR IGNORE INTO blobs VALUES (?,?,?)",
                       (rec["sha"], rec["kind"], bytes.fromhex(rec["hex"])))
        elif k == "finish":
            db.execute("UPDATE runs SET finished_at=? WHERE run_id=?", (rec["finished_at"], run_id))
        elif k == "run":
            vals = [_j(rec.get(c)) if c in _RUN_JSON else rec.get(c) for c in RUN_COLS]
            db.execute(f"INSERT OR IGNORE INTO runs (run_id, {', '.join(RUN_COLS)}) "
                       f"VALUES (?{',?' * len(RUN_COLS)})", [run_id] + vals)
        else:
            self._battle(rec, run_id, pid, seq, cnt)

    def _battle(self, rec, run_id, pid, seq, cnt):
        db = self.db
        run = db.execute("SELECT pack_hash, engine_digest, stages FROM runs WHERE run_id=?", (run_id,)).fetchone()
        if run is None:
            raise LookupError(f"no runs row for run {run_id}: merge its run line first")
        pack, eng, stages = run
        stage = rec.get("stage")
        line = (json.loads(stages) if stages else {}).get(str(stage))
        site = rec.get("site")
        key = battle_key(rec["input_hash"], pack, eng)
        cur = db.execute("INSERT OR IGNORE INTO sightings VALUES (?,?,?,?,?,?,?,?,?)",
                         (key, run_id, pid, seq, rec.get("source"), site,
                          None if stage is None else str(stage), line, rec.get("record_id")))
        if cur.rowcount == 0:
            cnt["already"] += 1
            return
        cnt["spooled"] += 1  # a line merged before (crash between commit and unlink) counts only as `already`
        cnt["by_site"][site] = cnt["by_site"].get(site, 0) + 1
        outcome = (rec.get("result"), rec.get("damage"), rec.get("battle_secs"))
        old = db.execute("SELECT result, damage, battle_secs FROM battles WHERE battle_key=?", (key,)).fetchone()
        if old is None:
            vals = [_j(rec.get(f)) if f in _BATTLE_JSON else rec.get(f) for f, _ in _BATTLE_COLS]
            team = "-".join(str(x) for x in sorted(rec.get("heroes") or []))
            db.execute(f"INSERT INTO battles (battle_key, input_hash, pack_hash, engine_digest, team_key, "
                       f"{', '.join(c for _, c in _BATTLE_COLS)}) VALUES (?,?,?,?,?{',?' * len(_BATTLE_COLS)})",
                       [key, rec["input_hash"], pack, eng, team] + vals)
            cnt["inserted"] += 1
        elif tuple(old) == outcome:
            cnt["duplicates"] += 1
        else:
            db.execute("INSERT OR IGNORE INTO conflicts VALUES (?,?,?,?,?,?,?,?)",
                       (key, run_id, pid, seq, *outcome, rec.get("error")))
            cnt["conflicts"] += 1


def _blob(db, sha_, kind):
    row = db.execute("SELECT data FROM blobs WHERE sha256=?", (sha_,)).fetchone()
    if row is None:
        raise LookupError(f"missing {kind} blob {sha_}")
    return bytes(row[0])


def _uncanon(o):
    """Inverse of `canon` for a parsed team template: `{"$b": hex}` back to bytes."""
    if isinstance(o, dict):
        if len(o) == 1 and "$b" in o:
            return bytes.fromhex(o["$b"])
        return {k: _uncanon(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_uncanon(v) for v in o]
    return o


def rebuild(store, battle_key):
    """What `tools.lineup` needs to play a logged battle again: {data: the BtData bytes, team: the team template,
    roster: {hero id: msg.Hero bytes}, ults, task: the `_play` task}. Same input hash when played (OPT-21).
    The row holds all of it: `units` gives the played order of the heroes and every square (hero units, then
    subordinates), `hero_blobs` the heroes in that order. `subs` keys come back as ints (JSON made them strings), a value that is one unit (a blob logged before OPT-58) as a one-item list.
    The task's stage is the first sighting's (0 when none, or not a number); it is not an input.
    A template logged before OPT-27 carries its pet units as `pets` and has no `pet_start`; it comes back with
    `pet_start: None`.
    LookupError: unknown key, or a blob the row names is missing."""
    db = store.db
    row = db.execute("SELECT grp, rule, seed, ults, artifact_id, artifact_level, artifact_swap, units, hero_blobs, "
                     "data_blob, team_blob FROM battles WHERE battle_key=?", (battle_key,)).fetchone()
    if row is None:
        raise LookupError(f"no battle {battle_key}")
    grp, rule, seed, ults, art_id, art_level, swap, units, hero_blobs, data_blob, team_blob = row
    units, hero_blobs = json.loads(units), json.loads(hero_blobs)
    data = _blob(db, data_blob, "btdata_base")
    team = _uncanon(json.loads(_blob(db, team_blob, "team_template").decode("utf-8")))
    team["subs"] = {int(k): v if isinstance(v, list) else [v] for k, v in team["subs"].items()}  # OPT-58: old blobs hold one unit
    team.setdefault("pet_start", None)
    heroes = tuple(u[1] for u in units if u[0] == "hero")
    roster = {t: _blob(db, b, "hero") for t, b in zip(heroes, hero_blobs)}
    st = db.execute("SELECT stage FROM sightings WHERE battle_key=? ORDER BY rowid LIMIT 1", (battle_key,)).fetchone()
    stage = int(st[0]) if st and st[0] is not None and str(st[0]).lstrip("-").isdigit() else 0
    slots = tuple(u[2] for u in units if u[0] in ("hero", "sub"))
    task = (stage, grp, rule, heroes, seed, (art_id, art_level) if swap else None, slots)
    return {"data": data, "team": team, "roster": roster, "ults": json.loads(ults), "task": task}


HISTORY_ENV = "GAMELAB_HISTORY_DIR"
_SUMS = ("spooled", "inserted", "duplicates", "conflicts", "already", "truncated", "bad_lines", "gone")


def history_dir(path=None, cli=False):
    """`path`; else GAMELAB_HISTORY_DIR; else, with `cli` only, `<work>/history` (the hot-update work folder has no
    captures, so then the main work folder's, as tools/stage_pngs.py does). Never creates it."""
    if path:
        base = Path(path)
    elif os.environ.get(HISTORY_ENV):
        base = Path(os.environ[HISTORY_ENV]).expanduser()
    elif cli:
        wd = work_dir()
        base = (wd if (wd / "captures").is_dir() else main_checkout().parent / WORK_DIR_NAME) / "history"
    else:
        raise ValueError(f"no history folder: pass a path or set {HISTORY_ENV}")
    return ensure_outside_repo(base)


def _spool_only(base=None):
    """OPT-37: spool-only leaves every spool file for another machine's sweep. On when GAMELAB_HISTORY_SPOOL_ONLY is
    exactly "1", or when the history folder holds a `SPOOL_ONLY` file (a property of the folder, so a later run with
    no variable set cannot merge the files into a replica store)."""
    if os.environ.get("GAMELAB_HISTORY_SPOOL_ONLY") == "1":
        return True
    return base is not None and (Path(base) / "SPOOL_ONLY").exists()


def _zero():
    return {**dict.fromkeys(_SUMS, 0), "by_site": {}}


def _add(total, cnt):
    for k, v in cnt.items():
        if k == "by_site":
            for site, n in v.items():
                total["by_site"][site] = total["by_site"].get(site, 0) + n
        else:
            total[k] = total.get(k, 0) + v


def _merge_run(base, run_id, finished_at=None):
    """Merge every spool file of `run_id` (`-0` first, then by name); returns the summed counts."""
    spool = base / "spool"
    files = sorted(spool.glob(f"{run_id}-*.jsonl"), key=lambda p: (p.name != f"{run_id}-0.jsonl", p.name))
    total = _zero()
    with Store(base) as st:
        for f in files:
            _add(total, st.merge_file(f))
        if finished_at is not None:
            st.db.execute("UPDATE runs SET finished_at=? WHERE run_id=?", (finished_at, run_id))
    return total


_LOCKS = set()  # this process's open lock descriptors


def _close_locks_in_child():
    # closing a copy does not release the parent's lock; the child just must not hold a descriptor to it
    for fd in list(_LOCKS):
        try:
            os.close(fd)
        except OSError:
            pass
    _LOCKS.clear()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_close_locks_in_child)


def _take_lock(path):
    """Exclusive lock on `path` (created); the descriptor, or None when locking is unavailable. A sweep may remove
    the file between the open and the lock, so a file with no links left is opened again."""
    if fcntl is None:
        return None
    for _ in range(10):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            if os.fstat(fd).st_nlink == 0:
                os.close(fd)
                continue
        except OSError:
            os.close(fd)
            _unlink(path)
            return None
        _LOCKS.add(fd)
        return fd
    return None


class Run:
    def __init__(self, base, run_id, lock=None, apart=None):
        self.base, self.run_id, self._lock = base, run_id, lock
        self._apart = apart  # the folder of a run that is not confirmed yet, or whose files could not all be moved
        self._sure = False  # is an unconfirmed run confirmed?
        self._pid = os.getpid()  # a forked child's copy must not touch the parent's lock or files
        self._exc = sys.exc_info()[1]  # a handler already running at start is not an interruption of this run
        self.log = {"dir": str(apart or base), "run_id": run_id, "source": "optimizer"}  # the kwargs of Spool

    def release(self):
        """Give up the lock (once). The explicit unlock matters: a forked child's copy would keep it otherwise."""
        if self._pid != os.getpid():
            return
        fd, self._lock = self._lock, None
        if fd is not None and fd in _LOCKS:
            _LOCKS.discard(fd)
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    def confirmed(self):
        """The battles of an unconfirmed run may be stored from here on. Its workers have ended. OSError: some could not be moved; `finish`
        counts and deletes them."""
        self._sure = True
        head = f"{self.run_id}-0.jsonl"
        for f in sorted((self._apart / "spool").iterdir(), key=lambda p: p.name != head):  # the header first, as a merge wants it
            os.replace(f, self.base / "spool" / f.name)
        shutil.rmtree(self._apart)
        self._apart = None

    def _interrupted(self):
        # Limits: see the module docstring (re-raise of the creation-time exception, a swallowed exception,
        # another thread: finished; sys.exit(0) after the work, finish inside an except: unfinished).
        exc = sys.exc_info()[1]
        return exc is not None and exc is not self._exc

    def finish(self):
        # started_at/finished_at are metadata only: the engine never reads the wall clock
        if self._pid != os.getpid():
            return _zero()
        interrupted, left = self._interrupted(), {}
        try:
            if self._apart and self._sure:
                n = sum(b'"k":"battle"' in line for f in self._apart.glob("spool/*") for line in f.read_bytes().splitlines())
                shutil.rmtree(self._apart)
                if n:
                    left, interrupted = {"unstored": n}, True  # not a finished run: readers take the battles of one for all of them
            elif self._apart:
                shutil.rmtree(self._apart)
                _unlink(_lock_path(self.base, self.run_id))
                return {**_zero(), "unconfirmed": True}
            if _spool_only(self.base):  # the files stay for the machine that owns the store; only the lock goes
                head = self.base / "spool" / f"{self.run_id}-0.jsonl"
                if not interrupted:  # an interrupted run gets no finish line, as a swept one gets none
                    with open(head, "a", encoding="utf-8", newline="\n") as f:  # the merge sets finished_at from it
                        f.write(canon({"k": "finish", "finished_at": int(time.time())}) + "\n")
                kept = len(list((self.base / "spool").glob(f"{self.run_id}-*.jsonl")))
                _unlink(_lock_path(self.base, self.run_id))
                return {**_zero(), "kept": kept, **left}
            counts = _merge_run(self.base, self.run_id, finished_at=None if interrupted else int(time.time()))
            _unlink(_lock_path(self.base, self.run_id))  # still held: no sweep sees it free
            return {**counts, **left}
        finally:
            self.release()


def _apart(base, run_id):
    return base / "unconfirmed" / run_id


def _drop_lock(base, run_id):
    """Remove the lock file, but not before the run's unconfirmed folder: by a free lock the next sweep knows that the folder is dead."""
    if not _apart(base, run_id).exists():
        _unlink(_lock_path(base, run_id))


def start_run(tool, argv, meta, stages, path=None, cli=True, unconfirmed=False):
    base = history_dir(path, cli)
    run_id = secrets.token_hex(8)
    meta = meta or {}
    line = {"k": "run", **{c: meta.get(c) for c in RUN_COLS if c in meta}, "tool": tool, "argv": list(argv),
            "stages": {str(k): v for k, v in (stages or {}).items()}, "engine_digest": engine_digest(),
            "pid": os.getpid(), "process": _process_id(os.getpid()), "host": socket.gethostname(),
            "started_at": int(time.time())}
    line.pop("machine", None)
    apart = _apart(base, run_id) if unconfirmed else None
    spool = (apart or base) / "spool"
    (base / "spool").mkdir(parents=True, exist_ok=True)
    fd = _take_lock(_lock_path(base, run_id))
    try:
        spool.mkdir(parents=True, exist_ok=True)
        with open(spool / f"{run_id}-0.jsonl", "w", encoding="utf-8", newline="\n") as f:
            f.write(canon(line) + "\n")
    except BaseException:
        run = Run(base, run_id, fd)
        if apart:
            shutil.rmtree(apart, ignore_errors=True)
        _unlink(spool / f"{run_id}-0.jsonl")  # delete while still holding, as finish does: no sweep sees a
        _drop_lock(base, run_id)  # header with a free lock
        run.release()
        raise
    return Run(base, run_id, fd, apart)


def _header(base, run_id):
    """The run's parent line: the first line of `-0.jsonl`, else its `runs` row; None when neither exists."""
    f = base / "spool" / f"{run_id}-0.jsonl"
    try:
        with open(f, encoding="utf-8") as fh:
            rec = json.loads(fh.readline())
            if isinstance(rec, dict) and rec.get("k") == "run":
                return rec
    except (FileNotFoundError, ValueError):  # gone: another sweep merged it, the runs row answers
        pass
    db = base / "battles.db"
    if db.exists():
        with Store(base) as st:
            row = st.db.execute("SELECT host, pid, started_at FROM runs WHERE run_id=?",
                                (run_id,)).fetchone()
        if row:
            return {"host": row[0], "pid": row[1], "started_at": row[2]}
    return None


def _alive_nt(pid, kernel32=None, get_last_error=None):
    """Windows: is `pid` a running process? (`os.kill(pid, 0)` there sends CTRL_C_EVENT, it is no existence test.)
    `kernel32` and `get_last_error` are injectable for tests."""
    import ctypes
    if kernel32 is None:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        handle_t = ctypes.c_void_p
        kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel32.OpenProcess.restype = handle_t
        kernel32.GetExitCodeProcess.argtypes = [handle_t, ctypes.POINTER(ctypes.c_ulong)]
        kernel32.GetExitCodeProcess.restype = ctypes.c_int
        kernel32.CloseHandle.argtypes = [handle_t]
        kernel32.CloseHandle.restype = ctypes.c_int
        get_last_error = ctypes.get_last_error
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return get_last_error() == 5  # ERROR_ACCESS_DENIED: it exists, we may not open it
    try:
        code = ctypes.c_ulong()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        # shortcut: a process that exited with code 259 reads as alive (STILL_ACTIVE is the same number)
        return code.value == 259
    finally:
        kernel32.CloseHandle(handle)


PROC = Path("/proc")


def _start_ticks(pid):
    """Linux: when process `pid` began, in clock ticks since the machine's start; None when it cannot be read. No clock
    step changes it, but the reader's time namespace shifts it. A /proc of another PID namespace shows another process under the number, so it is not read."""
    try:
        if os.readlink(PROC / "self") != str(os.getpid()):
            return None
        # the name in brackets may hold blanks and brackets; starttime is field 22, the 20th after it (proc(5))
        return int((PROC / str(pid) / "stat").read_bytes().rpartition(b")")[2].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def _where():
    """Linux: the boot id, and what names this process's PID and time namespaces; None for each that cannot be read."""
    def read(get, name):
        try:
            return get(PROC / name)
        except (OSError, ValueError):
            return None
    return (read(lambda p: p.read_text(encoding="ascii").strip(), "sys/kernel/random/boot_id"),
            read(os.readlink, "self/ns/pid"), read(os.readlink, "self/ns/time"))


def _process_id(pid):
    """Linux: "<boot id>:<start in ticks>:pid:[<number>]:time:[<number>]", which no other process with the number `pid`
    has; without the namespaces when they cannot be read, None when the rest cannot."""
    ticks, (boot, *spaces) = _start_ticks(pid), _where()
    if ticks is None or boot is None:
        return None
    return ":".join([boot, str(ticks), *(spaces if all(spaces) else [])])


def _ident(head):
    """The header's `process` as (boot id, ticks, PID namespace, time namespace), the last two None when it does not name
    them (nor did the first headers with `process`); None when it cannot be read."""
    m = re.fullmatch(r"([0-9a-f-]{36}):([0-9]+)(?::(pid:\[[0-9]+\]):(time:\[[0-9]+\]))?", str(head.get("process")))
    return m and m.groups()


def _process_start(pid):
    """Linux: when process `pid` began, in seconds of today's wall clock; None when it cannot be read. Other systems have
    no /proc: `ps` on macOS gives the clock as it was at the start, so a clock set back since would make a live run dead."""
    ticks = _start_ticks(pid)
    try:
        boot = next(int(x[6:]) for x in (PROC / "stat").read_bytes().splitlines() if x.startswith(b"btime "))
    except (OSError, ValueError, StopIteration):
        return None
    return None if ticks is None else boot + ticks / os.sysconf("SC_CLK_TCK")


START_MARGIN = 86400  # seconds, for a header without `process`: see `_reused`


def _reused(head):
    """Is it shown that the living process with the header's number is not the run's own?
    A header with `process` (`_process_id`) says so itself, whatever the clock did: by another boot id, or by other ticks
    when the sweep reads them in the writer's PID and time namespaces. When the header names no namespaces, or they cannot
    be read here, other ticks show nothing. One without it (every run from before
    that field) has only `started_at`, a wall clock: the process must have begun over START_MARGIN after it. So a live run
    survives a clock set forward by up to one day in all (a wrong time zone makes 14 hours at most), and set back by any
    amount, which only hides a reuse. The price: a finished run that started less than a day before the process that has its
    number now is held back as live while that process lives; nothing is lost.
    shortcut: a forward step of over a day while such a run is open (a virtual machine paused that long) still looks like a
    reuse; no new run on Linux has such a header."""
    pid, started_at = head["pid"], head.get("started_at")
    if "process" in head:
        ident, ticks, (boot, *spaces) = _ident(head), _start_ticks(pid), _where()
        if ident is None or ticks is None or boot is None:
            return False
        return boot != ident[0] or (None not in spaces and spaces == [*ident[2:]] and str(ticks) != ident[1])
    if type(started_at) is not int or started_at <= 0:
        return False
    start = _process_start(pid)
    return start is not None and start > started_at + START_MARGIN


def _elsewhere(head):
    """Did the run start in a PID namespace of this machine start that is not shown to be the sweep's own? Its number then
    says nothing here, neither by a process that has it nor by none."""
    ident, (boot, space, _) = _ident(head), _where()
    return ident is not None and ident[2] is not None and boot in (None, ident[0]) and space != ident[2]


def _lives(head):
    """Does the run of this header, which has no lock file, still run? ValueError or OverflowError: the header is damaged."""
    return head.get("host") == socket.gethostname() and (_alive(head.get("pid")) and not _reused(head) or _elsewhere(head))


def _dead_apart(apart, base):
    """Is it shown that the run of the unconfirmed folder `apart` is dead? `start_run` holds the lock before it makes the folder. Without a
    lock file the header must say it; a run of another machine, or one that has no header yet, may be alive."""
    state = _lock_state(_lock_path(base, apart.name))
    if state:
        return state == "free"
    try:
        head = _header(apart, apart.name)
        return head is not None and head.get("host") == socket.gethostname() and not _lives(head)
    except (OSError, ValueError, OverflowError):
        return False


def _alive(pid):
    if pid is None:  # the record names no process
        return False
    if type(pid) is not int or pid <= 1:  # damaged: never a signal to it, and no guess whether the run lives
        raise ValueError(f"no process number: {pid!r}")
    if os.name == "nt":
        return _alive_nt(pid)
    try:
        # An exited process that nobody has reaped (a zombie) still answers: the lockless run then counts as live and
        # its spool waits for a later sweep; nothing is lost (OPT-40). Left so on purpose:
        # no run that took its lock is judged here, and a wrong "dead" would merge a live run's spool (OPT-25).
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:  # PermissionError: the process exists
        return True
    return True


def _lock_path(base, run_id):
    return base / "spool" / f"{run_id}.lock"


def _lock_state(path, reap=False):
    """"held" when another process holds the lock, "free" when the file exists and nobody does, else None
    (no fcntl, no file, unreadable, or flock failing). `reap` unlinks a free lock while the shared lock is held."""
    if fcntl is None:
        return None
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return None
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            return "held"
        except OSError:
            return None
        if reap:
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
        return "free"
    finally:
        os.close(fd)


def _unlink(path):
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def sweep(path=None, cli=True):
    base = history_dir(path, cli)
    for apart in base.glob("unconfirmed/*"):
        if _dead_apart(apart, base):
            shutil.rmtree(apart, ignore_errors=True)  # another sweep may be at it
    total = {**_zero(), "runs_merged": 0, "runs_live": 0, "orphans": 0, "damaged": 0}
    if _spool_only(base):
        return total
    spool = base / "spool"
    ids = sorted({p.name.rpartition("-")[0] for p in spool.glob("*-*.jsonl")}) if spool.is_dir() else []
    for run_id in ids:
        head = _header(base, run_id)
        if head is None:
            total["orphans"] += 1
            continue
        state = _lock_state(_lock_path(base, run_id))
        if state is None:
            try:
                live = _lives(head)
            except (ValueError, OverflowError):  # OverflowError: os.kill takes no number that long
                print(f"warning: battle history: the record of run {run_id} is damaged, it names process {head['pid']!r}: "
                      f"nothing of it is merged, its files stay in {spool}", file=sys.stderr)
                total["damaged"] += 1
                continue
        else:
            live = state == "held"
        if live:
            total["runs_live"] += 1
        else:
            _add(total, _merge_run(base, run_id))
            total["runs_merged"] += 1
            _drop_lock(base, run_id)
    if spool.is_dir():  # locks of runs that left no spool file
        for lock in sorted(spool.glob("*.lock")):
            if re.fullmatch(r"[0-9a-f]+", lock.stem) and not any(spool.glob(f"{lock.stem}-*.jsonl")) and not _apart(base, lock.stem).exists():
                _lock_state(lock, reap=True)
    return total


_PAST_COLS = ("file", "work", "stage", "grp", "rule", "line", "kind", "team", "team_key", "ord", "slots", "artifact",
              "level", "wins", "seeds", "damage_sum", "template_hash", "pack_hash")


def _team_key(team):
    return "-".join(str(x) for x in sorted(team or []))


def _past_rows(name, work, doc):
    """The `past_results` rows of one saved result (a dict with `stages`), as tuples of _PAST_COLS."""
    inp = doc.get("inputs") if isinstance(doc.get("inputs"), dict) else {}
    tail = (inp.get("template_hash"), inp.get("pack_hash"))
    rows = []
    for stage, st in doc["stages"].items():
        head = (name, work, str(stage), st.get("group"), st.get("rule"), st.get("line"))
        for e in st.get("ranking") or []:
            rows.append(head + ("ranking", _j(e.get("team")), _team_key(e.get("team")), None, None, None, None,
                                e.get("wins"), e.get("seeds"), e.get("damage")) + tail)
        for e in st.get("placed") or []:
            rows.append(head + ("placed", _j(e.get("team")), _team_key(e.get("team")), _j(e.get("order")),
                                _j(e.get("slots")), None, None, e.get("wins"), e.get("seeds"), e.get("damage"))
                        + tail)
        for a in st.get("artifacts") or []:
            for e in a.get("ranking") or []:
                rows.append(head + ("artifact", None, _team_key(a.get("order")), _j(a.get("order")), None,
                                    e.get("artifact"), e.get("level"), e.get("wins"), e.get("seeds"),
                                    e.get("damage")) + tail)
    return rows


def default_backfill_dirs():
    seen, out = set(), []
    base = main_checkout().parent / WORK_DIR_NAME  # still the base folder when GAMELAB_WORK_DIR is set
    for d in (base / "lineup", hotupdate_work_dir() / "lineup", work_dir() / "lineup"):
        if d.is_dir() and d.resolve() not in seen:
            seen.add(d.resolve())
            out.append(d)
    return out


def backfill(store, dirs):
    """Import the saved results of `dirs` into `past_results`; returns the counts dict."""
    cnt = {"imported": 0, "already": 0, "no_stages": 0, "unreadable": 0, "rows": {}}
    db, seen = store.db, set()
    for d in dirs:
        d = Path(d).resolve()
        if d in seen:
            continue
        seen.add(d)
        for f in sorted(d.glob("*.json")):
            if db.execute("SELECT 1 FROM past_files WHERE work=? AND file=?", (str(d), f.name)).fetchone():
                cnt["already"] += 1
                continue
            try:
                doc = json.loads(f.read_text(encoding="utf-8"))
            except (ValueError, OSError):  # includes UnicodeDecodeError and JSONDecodeError
                cnt["unreadable"] += 1
                continue
            if not isinstance(doc, dict) or not isinstance(doc.get("stages"), dict):
                cnt["no_stages"] += 1
                continue
            try:
                rows = _past_rows(f.name, str(d), doc)
            except (AttributeError, TypeError):
                cnt["unreadable"] += 1
                continue
            db.execute("BEGIN IMMEDIATE")
            try:
                if db.execute("SELECT 1 FROM past_files WHERE work=? AND file=?", (str(d), f.name)).fetchone():
                    db.execute("ROLLBACK")  # a concurrent backfill imported it first
                    cnt["already"] += 1
                    continue
                db.execute("INSERT INTO past_files VALUES (?,?,?)", (str(d), f.name, len(rows)))
                db.executemany(f"INSERT INTO past_results ({', '.join(_PAST_COLS)}) "
                               f"VALUES ({','.join('?' * len(_PAST_COLS))})", rows)
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise
            cnt["imported"] += 1
            for r in rows:
                cnt["rows"][r[6]] = cnt["rows"].get(r[6], 0) + 1
    return cnt


def summary(counts):
    if "unconfirmed" in counts:
        return "history: nothing is stored, because the stock engine has not confirmed the battles of this run"
    if "unstored" in counts:
        n = counts["unstored"]
        return (f"history: this run is confirmed, but {n} of its battles could not be stored\n"
                + summary({k: v for k, v in counts.items() if k != "unstored"}))
    if "kept" in counts:
        return f"history: spool kept for another machine ({counts['kept']} files)"
    sites = ", ".join(f"{k} {v}" for k, v in sorted(counts["by_site"].items(), key=lambda x: str(x[0])))
    return (f"history: {counts['spooled']} battles spooled{f' ({sites})' if sites else ''}, "
            f"{counts['inserted']} inserted, {counts['duplicates']} duplicates, {counts['conflicts']} conflicts")


def stats(path=None, cli=True):
    """Counts only: runs, battles, sightings, stages, conflicts, blobs. No uid, no hero IDs."""
    base = history_dir(path, cli)
    out = {"runs": 0, "runs_finished": 0, "battles": 0, "wins": 0, "losses": 0, "errors": 0, "sightings": {},
           "stages": 0, "conflicts": 0, "blobs": {}, "past_results": 0, "past_teams": 0, "past_team_stages": 0}
    if not (base / "battles.db").exists():
        return out
    with Store(base) as st:
        q = lambda sql: st.db.execute(sql).fetchall()  # noqa: E731
        out["runs"], out["runs_finished"] = q("SELECT COUNT(*), COUNT(finished_at) FROM runs")[0]
        out["battles"], w, e = q("SELECT COUNT(*), COALESCE(SUM(result=1),0), COALESCE(SUM(result IS NULL),0) "
                                 "FROM battles")[0]
        out["wins"], out["errors"], out["losses"] = w, e, out["battles"] - w - e
        out["sightings"] = {f"{src}/{site}": n for src, site, n in
                            q("SELECT source, site, COUNT(*) FROM sightings GROUP BY 1, 2 ORDER BY 1, 2")}
        out["stages"] = q("SELECT COUNT(DISTINCT stage) FROM sightings")[0][0]
        out["conflicts"] = q("SELECT COUNT(*) FROM conflicts")[0][0]
        out["blobs"] = {k: n for k, n in q("SELECT kind, COUNT(*) FROM blobs GROUP BY 1 ORDER BY 1")}
        out["past_results"] = q("SELECT COUNT(*) FROM past_results")[0][0]
        out["past_teams"], out["past_team_stages"] = q(
            "SELECT COUNT(*), COUNT(DISTINCT stage) FROM (SELECT DISTINCT stage, team_key FROM past_results "
            "WHERE kind='ranking' AND wins>=1)")[0]
    return out


def mark_unfinished(run_ids, path=None, cli=True):
    """OPT-38: clear `finished_at` of the given runs in one transaction. Returns {run_id: old finished_at or None}
    (ids deduplicated, order kept). An unknown id raises LookupError and nothing changes; a missing store too."""
    base = history_dir(path, cli)
    if not (base / "battles.db").exists():
        raise LookupError(f"no store at {base / 'battles.db'}: nothing changed")
    ids = list(dict.fromkeys(run_ids))
    out = {}
    with Store(base) as st:
        db = st.db
        db.execute("BEGIN IMMEDIATE")
        try:
            for rid in ids:
                row = db.execute("SELECT finished_at FROM runs WHERE run_id=?", (rid,)).fetchone()
                if row is not None:
                    out[rid] = row[0]
            missing = [r for r in ids if r not in out]
            if missing:
                raise LookupError(f"unknown run id(s): {', '.join(missing)}: nothing changed")
            for rid, old in out.items():
                if old is not None:
                    db.execute("UPDATE runs SET finished_at=NULL WHERE run_id=?", (rid,))
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
    return out


def _attach_ro(db, name, path):
    """Attach the store file `path` so that nothing is written, not even beside it. In WAL mode SQLite makes a -shm
    file for every reader, so such a file is read as unchanging (`immutable`); with a -wal beside it that would miss
    rows, so it is refused."""
    if not path.is_file():
        raise ValueError(f"no store at {path}")
    with open(path, "rb") as f:
        wal = 2 in f.read(20)[18:20]  # the file format's read and write version: 2 is WAL
    beside = path.with_name(path.name + "-wal")
    if wal and beside.exists() and beside.stat().st_size:
        raise ValueError(f"{path} has changes in its -wal file: close what uses it first")
    db.execute(f"ATTACH ? AS {name}", (f"{path.as_uri()}?{'immutable=1' if wal else 'mode=ro'}",))
    ver = db.execute(f"PRAGMA {name}.user_version").fetchone()[0]
    if ver != SCHEMA_VERSION:
        raise ValueError(f"{path} has schema version {ver}, this code reads {SCHEMA_VERSION}")
    db.execute(f"PRAGMA {name}.cache_size = -65536")  # 64 MB: with the sort's share all the memory a compare takes


SHOWN = 20  # keys that a compare names per table; the total stands beside them


def _check_store(name, path):
    """ValueError when SQLite finds the file damaged: a row that an index does not list, or a page that is no page.
    Not found is a changed value inside a whole row: SQLite keeps no checksum."""
    db = sqlite3.connect("file::memory:", uri=True, timeout=60, isolation_level=None)
    try:
        _attach_ro(db, name, path)
        said = db.execute(f"PRAGMA {name}.integrity_check(1)").fetchone()[0]
    except sqlite3.OperationalError:  # locked, or not to be opened: that says nothing about damage
        raise
    except sqlite3.DatabaseError as e:
        said = str(e)
    finally:
        db.close()
    if said != "ok":
        raise ValueError(f"{path} is damaged: {said}")


def _columns(db, name, table):
    return [r[1] for r in db.execute(f'PRAGMA {name}.table_info("{table}")')]


def _key(db, name, table):
    """The columns that name a row: the primary key, else the first unique index over plain columns, else None."""
    pk = sorted((r[5], r[1]) for r in db.execute(f'PRAGMA {name}.table_info("{table}")') if r[5])
    if pk:
        return [c for _, c in pk]
    for r in db.execute(f'PRAGMA {name}.index_list("{table}")').fetchall():
        if r[2] and not r[4]:
            cols = [c[2] for c in db.execute(f'PRAGMA {name}.index_info("{r[1]}")')]
            if None not in cols:
                return cols
    return None


def _numbered(db, table):
    """Is the key a number that SQLite gave (INTEGER PRIMARY KEY)? Then the same key says nothing about the content."""
    pk = [r[2] for r in db.execute(f'PRAGMA here.table_info("{table}")') if r[5]]
    return len(pk) == 1 and pk[0].upper() == "INTEGER"


def _tally(rows):
    """(how many, the first SHOWN of them) without keeping the rest."""
    n, first = 0, []
    for row in rows:
        n += 1
        if n <= SHOWN:
            first.append(row)
    return n, first


def _only(db, a, b, table, key):
    """The keys, none of their columns NULL, that `a.table` has and `b.table` has not: both walked in key order."""
    names = ", ".join(f'x."{c}"' for c in key)
    same = " AND ".join(f'y."{c}" = x."{c}"' for c in key)
    whole = " AND ".join(f'x."{c}" IS NOT NULL' for c in key)
    return _tally(db.execute(f'SELECT {names} FROM {a}."{table}" x WHERE {whole} AND NOT EXISTS '
                             f'(SELECT 1 FROM {b}."{table}" y WHERE {same})'))


def _whole_rows(db, table, cols, key=()):
    """((only here), (only there)) by whole rows, where equal rows count as often as they stand: for a table without a
    key, and with `key` for the rows with a NULL in it. SQLite lets any number of those in, so NULL names no row."""
    names = ", ".join(f'"{c}"' for c in cols)
    where = "WHERE " + " OR ".join(f'"{c}" IS NULL' for c in key) if key else ""
    n, first = [0, 0], ([], [])
    for *row, d in db.execute(f'SELECT {names}, SUM("#") FROM (SELECT {names}, 1 AS "#" FROM here."{table}" {where} '
                              f'UNION ALL SELECT {names}, -1 FROM there."{table}" {where}) '
                              f'GROUP BY {names} HAVING SUM("#") <> 0'):
        side = d < 0
        n[side] += abs(d)
        first[side].extend([tuple(row)] * min(abs(d), SHOWN - len(first[side])))
    return (n[0], first[0]), (n[1], first[1])


def _differ(db, table, key, cols):
    """The keys in both stores whose `cols` are not the same. NOT INDEXED: `there` is read from front to back. A copied
    store has its rows in the same order, so the look-ups here go forward too; in key order both files would be read
    all over the disk."""
    names = ", ".join(f'x."{c}"' for c in key)
    same = " AND ".join(f'y."{c}" = x."{c}"' for c in key)
    other = " OR ".join(f'x."{c}" IS NOT y."{c}"' for c in cols)
    return _tally(db.execute(f'SELECT {names} FROM there."{table}" x NOT INDEXED CROSS JOIN here."{table}" y '
                             f'ON {same} WHERE {other}'))


def _compare_table(db, table, sides, out):
    if len(sides) == 1:
        cols = _key(db, sides[0], table) or _columns(db, sides[0], table)
        names = ", ".join(f'"{c}"' for c in cols)
        n, first = _tally(db.execute(f'SELECT {names} FROM {sides[0]}."{table}"'))
        out["tables"][table] = (n, 0) if sides == ["here"] else (0, n)
        if sides == ["there"]:
            out["keys"][table, "only there"] = n, first
        return
    mine, others = (_columns(db, n, table) for n in ("here", "there"))
    more = [c for c in others if c not in mine]
    if more:
        out["columns"][table] = more
    cols = [c for c in mine if c in others]
    key = _key(db, "here", table)
    if key != _key(db, "there", table):
        raise ValueError(f"table {table} has another key in the two stores")
    if not key and len(cols) < len(mine):
        raise ValueError(f"table {table} has no key, and lacks columns in the other store: its rows cannot be told apart")
    (here, _), (there, shown) = _whole_rows(db, table, cols, key or ())
    if key:
        n, first = _only(db, "there", "here", table, key)
        here, there, shown = here + _only(db, "here", "there", table, key)[0], there + n, (first + shown)[:SHOWN]
        if table == "battles" or _numbered(db, table):
            out["keys"][table, "differ"] = _differ(db, table, key, ("result", "damage", "battle_secs")
                                                   if table == "battles" else cols)
    out["tables"][table] = here, there
    out["keys"][table, "only there"] = there, shown


def compare(other, path=None, cli=True):
    """What does the store `other` (a history folder or its battles.db) hold that this one lacks, and the reverse.

    {"tables": {table: (rows only here, rows only there)}, "shared": battles in both, "differ": those of them with
    another (result, damage, battle_secs), the outcome that `merge_file` compares too, "columns": {table: [columns only
    there]}, "keys": {(table, "only there" or "differ"): (total, the first SHOWN keys)}, "spool": (files not merged
    here, there)}. Every table of either file counts. A row is known by its primary key, else by its unique index
    (sightings, conflicts), else by all its columns (past_results), as is a row with a NULL in its key. Other columns of a
    shared row are compared only where the key is a number that SQLite gave.

    ValueError or sqlite3.Error: no comparison was possible; a damaged file is one reason (`_check_store`). A merge that
    runs meanwhile waits for one query; the longest is the check of the whole file. Its timeout is 60 s, and its spool
    file stays when that is too short."""
    mine, other = history_dir(path, cli) / "battles.db", Path(other).expanduser().absolute()
    if not other.is_file():
        other = other / "battles.db"
    spools = [{p.parent.resolve() / "spool", p.resolve().parent / "spool"} for p in (mine, other)]
    mine, other = mine.resolve(), other.resolve()  # the file itself: a -wal stands beside it and not beside a link
    if mine.is_file() and other.is_file() and mine.samefile(other):
        raise ValueError(f"both are the same file: {mine}")
    with ThreadPoolExecutor(2) as pool:
        for check in [pool.submit(_check_store, n, p) for n, p in (("here", mine), ("there", other))]:
            check.result()
    db = sqlite3.connect("file::memory:", uri=True, timeout=60, isolation_level=None)
    try:
        _attach_ro(db, "here", mine)
        _attach_ro(db, "there", other)
        db.execute("PRAGMA temp_store = FILE")  # the sort of whole rows goes to the temporary folder
        tables = {n: {r[0] for r in db.execute(f"SELECT name FROM {n}.sqlite_master WHERE type='table' "
                                               f"AND name NOT LIKE 'sqlite!_%' ESCAPE '!'")} for n in ("here", "there")}
        if not all("battles" in t for t in tables.values()):
            raise ValueError("a store without a battles table")
        out = {"tables": {}, "columns": {}, "keys": {}}
        for table in sorted(tables["here"] | tables["there"]):
            _compare_table(db, table, [n for n in ("here", "there") if table in tables[n]], out)
        out["shared"] = db.execute("SELECT COUNT(*) FROM there.battles").fetchone()[0] - out["tables"]["battles"][1]
        out["differ"] = out["keys"].get(("battles", "differ"), (0, []))[0]
    finally:
        db.close()
    out["spool"] = tuple(sum(len(list(d.glob("*.jsonl"))) for d in dirs) for dirs in spools)
    return out


def print_compare(c):
    """Print what `compare` found; True when this store lacks something or a shared row differs."""
    for table, (here, there) in c["tables"].items():
        print(f"{table}: only here {here}, only there {there}")
    print(f"shared battles {c['shared']}, with another result {c['differ']}")
    for table, cols in c["columns"].items():
        print(f"{table}: columns only there: {', '.join(cols)}")
    for (table, what), (n, first) in c["keys"].items():
        if n:
            print(f"{table}: {what}, {len(first)} of {n} shown: {', '.join(canon(k)[:200] for k in first)}")
    if any(c["spool"]):
        print(f"spool files not merged: {c['spool'][0]} here, {c['spool'][1]} there")
    lost = bool(c["columns"]) or any(n for n, _ in c["keys"].values())
    if lost:
        print("this store lacks something of the other, or a shared row differs")
    elif c["spool"][1]:
        print("not proven: the other's spool files hold battles that are in no store. Merge them there, then compare again")
    else:
        print("this store holds every row of the other by its key, and every shared battle has the same outcome")
    return lost or c["spool"][1] > 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.history", description="Battle history store (OPT-21)")
    ap.add_argument("--dir", help="history folder (default: GAMELAB_HISTORY_DIR, else <work>/history)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("stats", help="print counts (no uid, no hero IDs)")
    sub.add_parser("sweep", help="merge the spool files of runs whose process is gone")
    mu = sub.add_parser("mark-unfinished", help="clear finished_at of runs that were interrupted (OPT-38)")
    mu.add_argument("run_ids", nargs="+", help="run ids, exactly as stored")
    bf = sub.add_parser("backfill", help="import old saved results (lineup/*.json) into past_results")
    bf.add_argument("dirs", nargs="*", help="folders of saved results (default: lineup/ of the work folders)")
    cp = sub.add_parser("compare", help="which rows of another store this one lacks; reads only. Exit 0: none, "
                                        "1: some, spool files, or another result, 2: could not compare")
    cp.add_argument("other", help="the other history folder, or its battles.db")
    args = ap.parse_args(argv)
    if args.cmd == "compare":
        try:
            c = compare(args.other, args.dir, cli=True)
        except (ValueError, OSError, sqlite3.Error) as e:
            print(f"cannot compare: {e}", file=sys.stderr)
            return 2
        return 1 if print_compare(c) else 0
    if args.cmd == "backfill":
        with Store(history_dir(args.dir, cli=True)) as st:
            c = backfill(st, args.dirs or default_backfill_dirs())
        print(f"files imported {c['imported']}, skipped: already {c['already']}, no stages {c['no_stages']}, "
              f"unreadable {c['unreadable']}")
        print("rows " + (", ".join(f"{k} {v}" for k, v in sorted(c["rows"].items())) or "0")
              + f" (total {sum(c['rows'].values())})")
        return 0
    if args.cmd == "mark-unfinished":
        try:
            old = mark_unfinished(args.run_ids, args.dir, cli=True)
        except LookupError as e:
            sys.exit(str(e))
        for rid, was in old.items():
            print(f"{rid}: finished_at {was} cleared" if was is not None
                  else f"{rid}: not marked finished, nothing to clear")
        print(f"cleared {sum(v is not None for v in old.values())} of {len(old)} runs")
        return 0
    if args.cmd == "sweep":
        c = sweep(args.dir, cli=True)
        print(summary(c))
        print(f"runs merged {c['runs_merged']}, live {c['runs_live']}, orphans {c['orphans']}, already "
              f"{c['already']}, truncated {c['truncated']}, bad lines {c['bad_lines']}, damaged {c['damaged']}")
        return 0
    s = stats(args.dir, cli=True)
    print(f"runs {s['runs']} ({s['runs_finished']} finished)")
    print(f"battles {s['battles']} (wins {s['wins']}, losses {s['losses']}, errors {s['errors']})")
    print("sightings " + (", ".join(f"{k} {v}" for k, v in s["sightings"].items()) or "0"))
    print(f"stages {s['stages']}, conflicts {s['conflicts']}")
    print("blobs " + (", ".join(f"{k} {v}" for k, v in s["blobs"].items()) or "0"))
    print(f"past results {s['past_results']}; ranking teams with a win: {s['past_teams']} (stage, team set) "
          f"across {s['past_team_stages']} stages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
