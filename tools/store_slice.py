"""The part of the history store that the push plan and the mode climbs read, as files that can travel (ENV-12).

    .venv/bin/python -m tools.store_slice sync [--dir DIR]
    .venv/bin/python -m tools.store_slice build [--dir DIR]
    .venv/bin/python -m tools.store_slice check --acct NAME [--day YYYY-MM-DD] [--dir DIR]

Why: `<history>/battles.db` never leaves its machine, and a copy of it on the PC would be a second store that drifts.
Without it `tools.push` has no plan and a climb silently loses its shared starts. So the machine that owns the store
writes what those readers need as text files, and the other machine makes a store of its own from them, with the schema
of its own code. No reader knows the difference. Nothing on the PC runs `build`, so `history/slice` is in no scope
of `scripts/pc.py`, and what runs there does without the store: a Dream Realm climb names its start with `--teams FILE`.

What it leaves out: of the battles only site `team` travels. `tools.push climb` also reads others: the formations that won
every seed at any site but `flip` (a square search, `tools.lineup_seeds.seed_winners`) and the battles of `tools.push` itself (site
`push`). On a built store it runs, but it does not try those, so it can name a search for a stage that it passes on the real store.
No reader of `check` is a climb of `tools.push`.

`sync` reads the store (read-only) and writes `<history>/slice/`:

    runs.jsonl                    every run, without the columns of LOCAL_RUN_COLS
    blobs.jsonl                   the blobs of BLOB_KINDS, base64
    shares.jsonl                  share_lineups and share_sightings
    team/<stage>/<run_id>.jsonl   each sighting at site `team` with its whole battle row, by rowid
    index.json                    of each team file: rows, first and last rowid, size, sha256

One JSON object a line, sorted keys. The first three end with `{"end": N}`, so that a cut file shows; a team file is
held to the sha256 of the index. All of it is the store of one moment: the runs, the blobs, the shares and the row
range of each team file come from one transaction, and the team rows are read afterwards up to that range (sightings and
battles are insert-only), so that a merge does not have to wait for the whole read. A team file whose rows, range and
size are those of the index is not read again; delete `slice/` to have everything read. A file is written beside its
place and moved, and only when its bytes change; the index goes last.

What names a machine stays behind: LOCAL_RUN_COLS, and `past_results`, whose `work` is a folder. The `options` of a run
hold no path (READ IN CODE tools/lineup.py `_history_meta`, RESULT_OPTIONS: choices, numbers and id lists;
tools/share_image.py and tools/records.py log none). Free text could still bring one one day, so `sync` stops at the
first row with an absolute or home path in it (`names_a_path`) and says which table it is.

`build` makes `<history>/battles.db` from the slice through `tools.records.open_store` and writes `slice.stamp`, the
sha256 of every file it loaded. With only new team files it adds them to a copy; when one changed or went it makes the
store anew. Both happen beside, and the whole store is moved into place, so a build that is killed leaves the old one.
The three small files are loaded whole each time one of them changed. A `battles.db` that `build` did not make (it
marks its own with APPLICATION_ID) is never touched: exit 2. One build at a time (`slice.lock`, a flock: it goes with
its process, however that ends).

`check` runs `sync`, builds a store in `<work>/store-slice/` and starts each of READERS twice, with the real store and
with the built one, on one day. Equal means the same bytes on stdout, not none, and the same exit code; one that is not
0 is named (a plan with a gap ends with 1). A reader that ends with an error and a message on stderr on both stores
stopped early: it compared nothing, so it is counted by itself and not as equal. No reader plays a battle. The outputs
stay in that folder, the built store goes. A merge or a new login between the two starts of a reader makes it differ
too: a store that changed since `sync` read it is named, then run the check again.

Exit: 0 done (check: all equal), 1 no store, a table missing, a row or a file that cannot be used, or a reader that
differs or stopped early, 2 bad use, a folder inside the repository, or a `battles.db` of another origin.
"""
import argparse
import base64
import contextlib
import datetime
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows: no flock, so no lock (as tools.history); builds run in WSL
    fcntl = None

from gamelab.paths import REPO_ROOT, InsideRepoError, ensure_outside_repo
from tools import accounts, history, nearby, records

VERSION = 1
APPLICATION_ID = 0x534C4943  # in the header of a store that `build` made
LOCAL_RUN_COLS = ("argv", "pid", "host", "machine")  # they name the machine and its folders
# Written out, not taken from tools.history: a column added there must not travel before somebody has looked at it.
RUN_COLS = ("run_id", "tool", "started_at", "finished_at", "uid", "account_state", "login_ms", "template_hash",
            "captures_digest", "pack_hash", "engine_digest", "code_digest", "ults", "buff", "options", "seed_list",
            "stages", "spooled", "inserted", "duplicates", "conflicts")
SIGHTING_COLS = ("battle_key", "run_id", "pid", "seq", "source", "site", "stage", "line", "record_id")
BATTLE_COLS = ("battle_key", "input_hash", "pack_hash", "engine_digest", "grp", "rule", "seed", "ults", "buff_id",
               "buff_level", "uid", "account_state", "artifact_id", "artifact_level", "artifact_swap", "team_key",
               "units", "hero_blobs", "data_blob", "team_blob", "result", "damage", "battle_secs", "error")
SHARE_COLS = {
    "share_lineups": ("type", "id", "entry_sha", "record_id", "grp", "std_lv", "param", "damage", "ts", "control",
                      "teams", "units", "artifacts", "round_damages"),
    "share_sightings": ("entry_sha", "capture", "stream", "frame", "pos", "svr_ms")}
BLOB_KINDS = ("btdata_base", "hero", "team_template")
TEAM_COLS = (*SIGHTING_COLS, *(c for c in BATTLE_COLS if c != "battle_key"))
TABLES = ("runs", "battles", "sightings", "blobs", *SHARE_COLS)
SMALL = ("runs.jsonl", "blobs.jsonl", "shares.jsonl")
STAGE = re.compile(r"[0-9A-Za-z_-]+")
TEAM_FILE = re.compile(r"team/[0-9A-Za-z_-]+/([0-9a-f]+)\.jsonl")
# In a line of JSON, where a backslash is written twice: ~/, /folder/, C:\ and \\server.
PATH = re.compile(r'~/|(?<![0-9A-Za-z_.)\]*-])/[^/\s"\\]+/|\b[A-Za-z]:\\\\|\\\\\\\\[A-Za-z]')
CHUNK = 2000  # rows
# `check`: (name, module and arguments, the option that sets the day, whether it wants the capture folders)
READERS = (
    ("push-plan", ("tools.push", "plan"), "--when", False),
    ("push-extend-plan", ("tools.push", "extend", "--plan"), "--when", False),
    ("primal-show", ("tools.primal", "show"), "--date", True),
    ("dream-realm-climb-show", ("tools.modes", "dream-realm", "--search", "climb", "--show"), "--date", True),
    ("dream-hunt-share-show", ("tools.modes", "dream-hunt", "--teams", "share:1", "--show"), "--date", True))


class SliceError(Exception):
    """What stops a command: one line, and the exit code."""

    def __init__(self, line, code=1):
        super().__init__(line)
        self.code = code


def names_a_path(line):
    """Does this line of JSON hold an absolute path or one below a home folder?"""
    return ("/" in line or ":\\" in line or "\\\\\\\\" in line) and PATH.search(line) is not None


def _dump(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"


def _row(table, cols, values):
    line = _dump(dict(zip(cols, values)))
    if names_a_path(line):
        raise SliceError(f"a row of {table} holds a path of this machine, which must not travel: nothing more was "
                         "written")
    return line


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _beside(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    return path.with_name(f".{path.name}.{os.getpid()}.new")


def _put(path, data):
    """Write `data` (bytes) to `path` unless it holds them already; True when it was written."""
    if path.is_file() and path.read_bytes() == data:
        return False
    new = _beside(path)
    try:
        new.write_bytes(data)
        os.replace(new, path)
    finally:
        new.unlink(missing_ok=True)
    return True


# ---- sync ------------------------------------------------------------------------------------------------------

def _read_index(folder):
    """{team file: its entry} of the slice in `folder`; None when it has no index. SliceError for one that cannot be
    read."""
    try:
        doc = json.loads((folder / "index.json").read_text(encoding="utf-8"))
        files = doc["files"]
        if doc["version"] != VERSION or not all(TEAM_FILE.fullmatch(rel) and e["sha256"] for rel, e in files.items()):
            raise ValueError("another format")
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError, AttributeError):
        raise SliceError("slice/index.json is cut or of another version: delete slice/ and run sync again") from None
    return files


def _select(db, table, cols, tail="", args=()):
    return db.execute(f"SELECT {', '.join(cols)} FROM {table} {tail}", args)


def _snapshot(db):
    """({small file: its bytes}, {team file: (stage, run_id, rows, first rowid, last rowid)}), all of one moment."""
    db.execute("BEGIN")
    try:
        have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        missing = [t for t in TABLES if t not in have]
        if missing:
            raise SliceError(f"the history store has no table {', '.join(missing)} (python -m tools.records harvest "
                             "adds the share tables)")
        groups = db.execute("SELECT stage, run_id, COUNT(*), MIN(rowid), MAX(rowid) FROM sightings WHERE site = 'team' "
                            "GROUP BY stage, run_id").fetchall()
        lines = {
            "runs.jsonl": [_row("runs", RUN_COLS, r) for r in _select(db, "runs", RUN_COLS, "ORDER BY rowid")],
            "blobs.jsonl": [_dump({"sha256": s, "kind": k, "data": base64.b64encode(d).decode()})
                            for s, k, d in _select(db, "blobs", ("sha256", "kind", "data"),
                                                   f"WHERE kind IN ({','.join('?' * len(BLOB_KINDS))}) ORDER BY sha256",
                                                   BLOB_KINDS)],
            "shares.jsonl": [_row(t, ("table", *cols), (t, *r)) for t, cols in SHARE_COLS.items()
                             for r in _select(db, t, cols, "ORDER BY rowid")]}
    finally:
        db.execute("ROLLBACK")
    team = {}
    for stage, run_id, *marks in groups:
        if not isinstance(stage, str) or not STAGE.fullmatch(stage):
            raise SliceError(f"a sighting has a stage that cannot name a folder: {str(stage)[:40]!r}")
        rel = f"team/{stage}/{run_id}.jsonl"
        if not TEAM_FILE.fullmatch(rel):
            raise SliceError(f"a sighting has a run id that is not hex: {str(run_id)[:40]!r}")
        team[rel] = (stage, run_id, *marks)
    return {name: "".join([*rows, _dump({"end": len(rows)})]).encode() for name, rows in lines.items()}, team


def _team_file(db, path, old, stage, run_id, rows, first, last):
    """Write one team file when its bytes are not those of `old`, its index entry: (new entry, written?)."""
    new, h, n, size = _beside(path), hashlib.sha256(), 0, 0
    cols = [("s." if c in SIGHTING_COLS else "b.") + c for c in TEAM_COLS]
    try:
        with open(new, "wb") as f:
            for r in _select(db, "sightings s JOIN battles b ON b.battle_key = s.battle_key", cols,
                             "WHERE s.stage = ? AND s.run_id = ? AND s.site = 'team' AND s.rowid <= ? ORDER BY s.rowid",
                             (stage, run_id, last)):
                data = _row("battles", TEAM_COLS, r).encode()
                f.write(data)
                h.update(data)
                n, size = n + 1, size + len(data)
        if n != rows:
            raise SliceError(f"stage {stage} of run {run_id} has {rows} sightings and {n} battles: the store changed "
                             "while it was read, or a battle row is missing")
        entry = {"rows": rows, "first": first, "last": last, "bytes": size, "sha256": h.hexdigest()}
        if old and old["sha256"] == entry["sha256"] and path.is_file() and path.stat().st_size == size:
            return entry, False
        os.replace(new, path)
        return entry, True
    finally:
        new.unlink(missing_ok=True)


def _same(path, old, rows, first, last):
    return (old is not None and (old["rows"], old["first"], old["last"]) == (rows, first, last) and path.is_file()
            and path.stat().st_size == old["bytes"])


def sync(base):
    """Bring `<base>/slice` in line with `<base>/battles.db`: {files, bytes, written, removed}."""
    base = ensure_outside_repo(base)
    folder = ensure_outside_repo(base / "slice")
    try:
        db = nearby.open_ro(base / "battles.db")
    except FileNotFoundError:
        raise SliceError("no history store (battles.db), so nothing to slice") from None
    db.isolation_level = None
    written = 0
    try:
        small, team = _snapshot(db)
        old, index = _read_index(folder) or {}, {}
        for rel, (stage, run_id, *marks) in sorted(team.items()):
            if _same(folder / rel, old.get(rel), *marks):
                index[rel] = old[rel]
                continue
            index[rel], new = _team_file(db, folder / rel, old.get(rel), stage, run_id, *marks)
            written += new
    except sqlite3.DatabaseError as e:
        raise SliceError(f"the history store cannot be read: {e}") from None
    finally:
        db.close()
    small["index.json"] = _dump({"version": VERSION, "files": index}).encode()
    written += sum(_put(folder / name, data) for name, data in small.items())  # the index is the last of them
    gone = [p for p in folder.glob("team/*/*.jsonl") if p.relative_to(folder).as_posix() not in index]
    for p in gone:
        p.unlink()
    return {"files": len(index) + len(small), "written": written, "removed": len(gone),
            "bytes": sum(e["bytes"] for e in index.values()) + sum(map(len, small.values()))}


# ---- build -----------------------------------------------------------------------------------------------------

def _small_rows(path):
    """([row], sha256) of one of the SMALL files, held to its last line."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise SliceError(f"slice/{path.name} is missing: run sync again") from None
    try:
        if not data.endswith(b"\n"):
            raise ValueError("cut")
        *rows, end = map(json.loads, data.splitlines())
        if end != {"end": len(rows)}:
            raise ValueError("cut")
    except ValueError:
        raise SliceError(f"slice/{path.name} is cut: delete it and run sync again") from None
    return rows, hashlib.sha256(data).hexdigest()


def _insert(db, table, cols, rows, name):
    try:
        db.executemany(f"INSERT OR IGNORE INTO {table} ({', '.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                       [[r[c] for c in cols] for r in rows])
    except KeyError as e:
        raise SliceError(f"slice/{name} has rows without {e}: it is of another version") from None


def _load_small(db, small):
    """Put the rows of the three small files in the place of what the store has of them."""
    for table in ("runs", "blobs", *SHARE_COLS):
        db.execute(f"DELETE FROM {table}")
    _insert(db, "runs", RUN_COLS, small["runs.jsonl"], "runs.jsonl")
    _insert(db, "blobs", ("sha256", "kind", "data"),
            [{**r, "data": base64.b64decode(r["data"])} for r in small["blobs.jsonl"]], "blobs.jsonl")
    for table, cols in SHARE_COLS.items():
        _insert(db, table, cols, [r for r in small["shares.jsonl"] if r["table"] == table], "shares.jsonl")


def _load_team(db, folder, rel):
    with open(folder / rel, encoding="utf-8") as f:
        while rows := [json.loads(line) for _, line in zip(range(CHUNK), f)]:
            _insert(db, "sightings", SIGHTING_COLS, rows, rel)
            _insert(db, "battles", BATTLE_COLS, rows, rel)


def _fill(base, folder, small, team):
    """Load `small` (None: leave them) and the `team` files into the store of `base`, in one transaction. No journal: the
    store is moved into place only when it is whole."""
    with records.open_store(base) as st:
        db = st.db
        db.execute("PRAGMA journal_mode = OFF")
        db.execute("PRAGMA synchronous = OFF")
        db.execute("PRAGMA cache_size = -262144")  # KiB: the keys are hashes, so their index is written all over
        db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        db.execute("BEGIN IMMEDIATE")
        if small is not None:
            _load_small(db, small)
        for rel in team:
            _load_team(db, folder, rel)
        db.execute("COMMIT")


def _is_ours(path):
    """Read from the file's header (bytes 68-71, the SQLite file format): a store whose writer was killed keeps a hot
    journal, and SQLite refuses to open that read-only."""
    with open(path, "rb") as f:
        head = f.read(72)
    return head[:16] == b"SQLite format 3\0" and head[68:] == APPLICATION_ID.to_bytes(4, "big")


def _refuse_foreign(path):
    if path.exists() and not _is_ours(path):
        raise SliceError("battles.db was not made from a slice (no stamp): it stays as it is", 2)


@contextlib.contextmanager
def _alone(base):
    """Hold `<base>/slice.lock`, or refuse: two builds would share `slice.new`. The file stays, the lock does not."""
    base.mkdir(parents=True, exist_ok=True)
    with open(base / "slice.lock", "a", encoding="utf-8") as f:
        if fcntl:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SliceError("another build of this store is running: wait for it, then run build again") from None
        yield


def build(folder, base):
    """Make or complete `<base>/battles.db` from the slice in `folder`: {files, loaded, how}, `how` one of "new",
    "added" and "unchanged"."""
    folder, base = Path(folder), ensure_outside_repo(base)
    _refuse_foreign(base / "battles.db")
    index = _read_index(folder)
    if index is None:
        raise SliceError("no slice/index.json: run sync on the machine that has the store")
    files, small = {}, {}
    for name in SMALL:
        small[name], files[name] = _small_rows(folder / name)
    runs = {r["run_id"] for r in small["runs.jsonl"]}
    for rel, entry in index.items():
        if TEAM_FILE.fullmatch(rel)[1] not in runs:
            raise SliceError(f"slice/runs.jsonl does not know the run of slice/{rel}: run sync again")
        try:
            files[rel] = _sha(folder / rel)
        except FileNotFoundError:
            raise SliceError(f"slice/{rel} is missing: run sync again") from None
        if files[rel] != entry["sha256"]:
            raise SliceError(f"slice/{rel} is cut or not the file of the index: delete it and run sync again")
    with _alone(base):
        return _bring(folder, base, index, files, small)


def _bring(folder, base, index, files, small):
    """`build` after its checks of the slice, with the lock held."""
    path, stamp, beside = base / "battles.db", base / "slice.stamp", base / "slice.new"
    journal = base / "battles.db-journal"
    old = None
    if path.exists() and not journal.exists():   # with a journal its last writer was killed: make the store anew
        try:
            doc = json.loads(stamp.read_text(encoding="utf-8"))
            old = doc["files"] if doc["version"] == VERSION else None
        except (FileNotFoundError, ValueError, KeyError, TypeError):
            pass  # a build that ended before its stamp: make the store anew
    if old == files:
        return {"files": len(files), "loaded": 0, "how": "unchanged"}
    if old is not None and all(files.get(rel) == s for rel, s in old.items() if rel not in SMALL):
        new = [rel for rel in files if rel not in old]
        changed = [n for n in SMALL if files[n] != old.get(n)]
        how, loaded = "added", len(new) + len(changed)
    else:
        how, loaded = "new", len(files)
    shutil.rmtree(beside, ignore_errors=True)
    try:
        if how == "added":
            beside.mkdir()
            shutil.copyfile(path, beside / "battles.db")
            _fill(beside, folder, small if changed else None, new)
        else:
            _fill(beside, folder, small, list(index))
        _refuse_foreign(path)             # one may have come while this one was made
        stamp.unlink(missing_ok=True)
        journal.unlink(missing_ok=True)   # before the move: it would be played back into the new store
        os.replace(beside / "battles.db", path)
    finally:
        shutil.rmtree(beside, ignore_errors=True)
    _put(stamp, _dump({"version": VERSION, "files": files}).encode())
    return {"files": len(files), "loaded": loaded, "how": how}


# ---- check -----------------------------------------------------------------------------------------------------

def run_reader(argv, base):
    """(exit code, stdout, stderr) of one reader with the history folder `base`."""
    p = subprocess.run([sys.executable, "-m", *argv], cwd=REPO_ROOT, stdin=subprocess.DEVNULL, capture_output=True,
                       env={**os.environ, history.HISTORY_ENV: str(base)})
    return p.returncode, p.stdout, p.stderr


def reader_argv(acct, day, streams):
    """[(name, argv)] of READERS for one account and day."""
    return [(name, [*argv, "--acct", acct, clock, day, *(streams if wants else ())])
            for name, argv, clock, wants in READERS]


def check(base, acct, day, run=run_reader):
    """Compare the readers on the store of `base` and on one built from its slice: the exit code."""
    base = ensure_outside_repo(base)
    t0 = time.monotonic()
    before = os.stat(base / "battles.db") if (base / "battles.db").is_file() else None
    facts = sync(base)
    t1 = time.monotonic()
    out = ensure_outside_repo(base.parent / "store-slice")
    scratch = out / f"check-{os.getpid()}"
    streams = sorted(str(p) for p in (base.parent / "captures" / "streams").glob("*") if p.is_dir())
    equal = early = 0
    try:
        (scratch / "history").mkdir(parents=True)
        (scratch / "learn").symlink_to(base.parent / "learn", target_is_directory=True)
        build(base / "slice", scratch / "history")
        t2 = time.monotonic()
        readers = reader_argv(acct, day, streams)
        for name, argv in readers:
            got = [run(argv, b) for b in (base, scratch / "history")]
            for which, (_, stdout, stderr) in zip(("store", "slice"), got):
                (out / f"{name}.{which}.txt").write_bytes(stdout)
                (out / f"{name}.{which}.err").write_bytes(stderr)
            (code, a, err), (code2, b, err2) = got
            if a == b and code == code2 != 0 and err.strip() and err2.strip():
                early += 1
                print(f"{name}: stopped early on both, exit {code}: {err.decode(errors='replace').strip().splitlines()[-1]}")
                continue
            same = a == b and a and code == code2
            equal += bool(same)
            if not same or code:
                print(f"{name}: {'equal' if a == b else 'different'} output of {len(a):,} and {len(b):,} bytes, exit "
                      f"{code} and {code2}; both are in {out.name}/")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)  # the link to learn/ goes, not what it points to
    now = os.stat(base / "battles.db")
    if (now.st_mtime_ns, now.st_size) != (before.st_mtime_ns, before.st_size):
        print("the store changed during the check (a merge): a difference may come from that, run it again")
    print(f"store readers equal on the slice: {equal} of {len(readers)}; "
          + (f"stopped early {early}; " if early else "") + f"{facts['files']:,} files, "
          f"{facts['bytes'] / 1e6:,.0f} MB; sync {t1 - t0:.0f} s; build {t2 - t1:.0f} s")
    return 0 if equal == len(readers) else 1


# ---- the command line ------------------------------------------------------------------------------------------

def _day(text):
    try:
        return datetime.date.fromisoformat(text).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a day (YYYY-MM-DD)") from None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.store_slice", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    sp = sub.add_parser("sync", help="write the slice of the history store (the store is only read)")
    bp = sub.add_parser("build", help="make the history store of a machine that has only the slice")
    cp = sub.add_parser("check", help="do the readers print the same on the store and on one built from its slice?")
    accounts.add_argument(cp)
    cp.add_argument("--day", type=_day, default=None, metavar="YYYY-MM-DD",
                    help="the readers' day (default: today, UTC)")
    for p in (sp, bp, cp):
        p.add_argument("--dir", default=None, help="history folder (default: GAMELAB_HISTORY_DIR, else <work>/history)")
    args = ap.parse_args(argv)
    t0 = time.monotonic()
    try:
        base = history.history_dir(args.dir, cli=True)
        if args.command == "check":
            accounts.resolve(ap, args.acct)
            day = args.day or datetime.datetime.now(datetime.timezone.utc).date().isoformat()
            return check(base, args.acct, day)
        if args.command == "sync":
            f = sync(base)
            print(f"slice: {f['files']:,} files, {f['bytes'] / 1e6:,.1f} MB; {f['written']:,} written, "
                  f"{f['removed']:,} removed; {time.monotonic() - t0:.0f} s")
        else:
            f = build(ensure_outside_repo(base / "slice"), base)
            print(f"store of the slice: {f['how']}; {f['loaded']:,} of {f['files']:,} files loaded; "
                  f"{time.monotonic() - t0:.0f} s")
    except InsideRepoError as e:
        print(f"store_slice {args.command}: {e}", file=sys.stderr)
        return 2
    except SliceError as e:
        print(f"store_slice {args.command}: {e}", file=sys.stderr)
        return e.code
    return 0


if __name__ == "__main__":
    sys.exit(main())
