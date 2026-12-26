"""The stored record formations as one file, for a machine without the history store (ENV-13).

    .venv/bin/python -m tools.record_file write [--dir DIR]
    .venv/bin/python -m tools.record_file check --since YYYY-MM-DD[THH:MM] [--dir DIR]

Why: a stage search plays the stored formations of the stage's group (OPT-26), and `<history>/battles.db` never leaves
its machine. A search on a spool-only machine (`tools.history._spool_only`, the PC) must play the same formations as one
where the store is, so it reads them from this file.

`write` makes `modes/state/record-formations.json` beside the history folder: the rows of
`tools.records.formations(store, None)` as they are, and for each group the accounts with a live fetch, the time of the
newest one (server time, ms) and `lineup_seeds.forms_digest` of the rows. It holds no clock and its keys are sorted, so
the same store gives the same bytes, and the file is written only when they change (in the history folder, which never
travels, then moved). It holds all groups. The folder is in the scope of `scripts/pc.py inputs --push`, which calls write() first.

`tools.lineup_seeds` reads the file on a spool-only machine, and there nothing else: one that is missing, cut or of
another version is a RuntimeError that names the command, never the old store. Where the store is, the store is read.

`check` counts how the saved results used the store: the result files (`lineup/*.json` of both work folders) newer than
--since (UTC) that carry `inputs.records`. The digest there is compared with the one of the formations of the file's
groups that were first seen (the earliest `record_sightings` server time) before the file was written: the newest, or
an older state (what was there at some earlier moment), or neither. A formation that came in while a search ran counts
as one it should have had.

Printed lines hold counts and times only. Exit: 0 done (check: every file used the newest), 1 no store here, or check
found another file, 2 bad use or a folder inside the repository.
"""
import argparse
import contextlib
import datetime
import json
import os
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

from gamelab.paths import InsideRepoError, ensure_outside_repo, hotupdate_work_dir
from tools import history, lineup_seeds, records

VERSION = 1
PUSH = "scripts/pc.py inputs --push"


def path_of(base):
    """The file of the history folder `base`: in the `modes/state` beside it, `<work>/modes/state` by default."""
    return ensure_outside_repo(Path(base).parent / "modes" / "state" / "record-formations.json")


def has_store(base):
    """Whether the store of the history folder `base` is the one to read: a spool-only machine has a copy at most."""
    return (Path(base) / "battles.db").is_file() and not history._spool_only(base)


@contextlib.contextmanager
def open_store(base):
    """The store, read-only and of one moment: every read inside sees the same state."""
    db = quote(str(Path(base) / "battles.db"))
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=60, isolation_level=None)
    try:
        con.execute("BEGIN")
        yield SimpleNamespace(db=con)
    finally:
        con.close()


def _rows(read):
    """The list of `read()`, [] when the store has not the tables or the columns yet."""
    try:
        return list(read())
    except sqlite3.OperationalError as e:
        if "no such table" in str(e) or "no such column" in str(e):
            return []
        raise


def _fetches(store):
    """[(group, uid, newest server time)] of the live fetches, as `lineup_seeds.fetched_groups` counts them."""
    return _rows(lambda: store.db.execute(
        "SELECT f.grp, a.uid, MAX(f.svr_ms) FROM record_fetches f JOIN record_fetch_accounts a ON a.session = f.session "
        "WHERE f.live = 1 GROUP BY f.grp, a.uid ORDER BY f.grp, a.uid"))


def build(store):
    """The bytes of the file for `store` (an object with `db`, as `records.formations` takes)."""
    groups = {}

    def of(grp):
        return groups.setdefault(grp, {"rows": [], "accounts": [], "fetched_ms": None})
    for bt_id, source, grp, teams, units in _rows(lambda: records.formations(store, None)):
        of(grp)["rows"].append([bt_id, source, teams, units])
    for grp, uid, ms in _fetches(store):
        of(grp)["accounts"].append(uid)
        of(grp)["fetched_ms"] = max(ms or 0, of(grp)["fetched_ms"] or 0)
    for grp, g in groups.items():
        g["digest"] = lineup_seeds.forms_digest(_forms(grp, g))
    doc = {"version": VERSION, "groups": {str(grp): g for grp, g in groups.items()}}
    return (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()


def _forms(grp, g):
    return [(bt_id, source, grp, teams, units) for bt_id, source, teams, units in g["rows"]]


def _now(base):
    """(the file, its bytes or None, the bytes the store gives now)."""
    path = path_of(base)
    with open_store(base) as store:
        new = build(store)
    return path, path.read_bytes() if path.is_file() else None, new


def write(path=None):
    """Bring the file of the history folder `path` (default: `history.history_dir`) in line with the store. Whether its
    bytes changed; False, and nothing written, on a machine that has no store."""
    base = history.history_dir(path, cli=True)
    if not has_store(base):
        return False
    file, old, new = _now(base)
    if new == old:
        return False
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = base / f"{file.name}.{os.getpid()}.tmp"  # not beside the file: what lies there travels, also half of a file
    try:
        tmp.write_bytes(new)
        os.replace(tmp, file)
    finally:
        tmp.unlink(missing_ok=True)
    return True


def stale(path=None):
    """Whether this machine has a store and the file is not what the store gives now."""
    base = history.history_dir(path, cli=True)
    if not has_store(base):
        return False
    _, old, new = _now(base)
    return new != old


def load(path=None):
    """{group: {"forms": rows as `records.formations` gives them, "accounts": {uid}, "fetched_ms"}} of the file. Raises
    RuntimeError when it is missing or cannot be used."""
    file = path_of(history.history_dir(path, cli=True))
    try:
        doc = json.loads(file.read_bytes())
        if doc["version"] != VERSION:
            raise ValueError("another version")
        out = {}
        for grp, g in doc["groups"].items():
            forms = _forms(int(grp), g)
            if lineup_seeds.forms_digest(forms) != g["digest"]:
                raise ValueError("rows that are not the digest's")
            out[int(grp)] = {"forms": forms, "accounts": set(g["accounts"]), "fetched_ms": g["fetched_ms"]}
        return out
    except FileNotFoundError:
        why = "is missing"
    except (ValueError, KeyError, TypeError, AttributeError):
        why = "is cut or of another version"
    raise RuntimeError(f"the file of the record formations {why}, and this machine has no history store of its own "
                       f"(modes/state/{file.name}; on the machine with the store: {PUSH})")


def newest_fetch(path=None):
    """The server time (ms) of the newest live fetch in what this machine reads, or None."""
    base = history.history_dir(path, cli=True)
    if history._spool_only(base):
        times = [g["fetched_ms"] for g in load(path).values()]
    elif has_store(base):
        with open_store(base) as store:
            times = [ms for _, _, ms in _fetches(store)]
    else:
        times = []
    return max((ms for ms in times if ms), default=None)


def line(forms, path=None):
    """What a run read: `forms` are the rows it got."""
    ms = newest_fetch(path)
    when = "none" if ms is None else f"{datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc):%Y-%m-%d %H:%M} UTC"
    return f"record formations: {len({f[2] for f in forms})} groups, {len(forms)} formations, newest fetch {when}"


def _states(forms, seen, until):
    """The digests of what `forms` were at each moment up to `until` (ms) when one was first seen, oldest first."""
    times = {f[0]: seen.get(f[0], 0) for f in forms}
    return [lineup_seeds.forms_digest([f for f in forms if times[f[0]] <= t])
            for t in sorted({t for t in times.values() if t <= until})]


def check(base, since):
    """{"newest", "older", "neither"}: how many result files each, for those written at or after `since` (epoch s)."""
    with open_store(base) as store:
        by_group = {}
        for f in _rows(lambda: records.formations(store, None)):
            by_group.setdefault(f[2], []).append(f)
        seen = dict(_rows(lambda: store.db.execute("SELECT bt_id, MIN(svr_ms) FROM record_sightings GROUP BY bt_id")))
    count = {"newest": 0, "older": 0, "neither": 0}
    work = Path(base).parent
    for folder in (work, hotupdate_work_dir(work)):
        for file in sorted((folder / "lineup").glob("*.json")):
            written = file.stat().st_mtime
            if written < since:
                continue
            try:
                doc = json.loads(file.read_bytes())
                used = doc["inputs"]["records"]["forms"]
                groups = {s["group"] for s in doc["stages"].values()}
            except (ValueError, KeyError, TypeError, AttributeError):  # no result, or one without record candidates
                continue
            states = _states([f for g in groups for f in by_group.get(g, ())], seen, written * 1000)
            count["newest" if states[-1:] == [used] else "older" if used in states else "neither"] += 1
    return count


def _since(text):
    try:
        t = datetime.datetime.fromisoformat(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is no YYYY-MM-DD[THH:MM]") from None
    return t if t.tzinfo else t.replace(tzinfo=datetime.timezone.utc)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.record_file", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    wp = sub.add_parser("write", help="bring the file in line with the history store (the store is only read)")
    cp = sub.add_parser("check", help="did the saved results use the newest stored formations?")
    cp.add_argument("--since", type=_since, required=True, metavar="YYYY-MM-DD[THH:MM]",
                    help="only the result files written since then (UTC, unless it names an offset)")
    for p in (wp, cp):
        p.add_argument("--dir", default=None, help="history folder (default: GAMELAB_HISTORY_DIR, else <work>/history)")
    args = ap.parse_args(argv)
    try:
        base = history.history_dir(args.dir, cli=True)
        if not has_store(base):
            print(f"record_file {args.command}: this machine has no history store of its own", file=sys.stderr)
            return 1
        if args.command == "write":
            changed = write(base)
            got = load(base)
            print(f"{line([f for g in got.values() for f in g['forms']], base)}; the file "
                  f"{'was written' if changed else 'is unchanged'}")
            return 0
    except InsideRepoError as e:
        print(f"record_file {args.command}: {e}", file=sys.stderr)
        return 2
    n = check(base, args.since.timestamp())
    print(f"result files with record candidates since {args.since:%Y-%m-%d %H:%M}: {sum(n.values())}; used the newest stored "
          f"formations: {n['newest']}; an older state: {n['older']}" + (f"; neither: {n['neither']}" if n["neither"] else ""))
    return 1 if n["older"] or n["neither"] else 0


if __name__ == "__main__":
    sys.exit(main())
