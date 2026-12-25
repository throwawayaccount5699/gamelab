"""Replay the stored records and compare every number of the battle output with the server's (SIM-19).

    .venv/bin/python -m tools.record_deep [--dir DIR] check [--rerun] [--bt-version V ...]
        [--order {id,cover}] [--cover-only] [--shard I/N]
    .venv/bin/python -m tools.record_deep [--dir DIR] all [--jobs N] [--cover-only] [--rerun] [--work DIR]
    .venv/bin/python -m tools.record_deep [--dir DIR] summary [--work DIR]

Why: the verdict of `tools.records check` compares four values (result, damage, seconds, each round's result and
damage), so a record passes it with other numbers off. This plays the same stored records in the hosted engine,
writes the same `record_checks` row, and beside it how many numbers were compared and which differ
(`tools.replay_battles.deep_diffs`, with its two rules "version label" and "control"). `tools/records.py` is one of the
`SEED_FILES` of `tools/lineup_seeds.py`: its bytes are in the key of every saved stage result made with record seeds,
so this lives beside it and never edits it.

Table `record_deep` in `<history>/battles.db`, one row per (record_id, engine_digest, pack_hash): `leaves` numbers
compared, `differ` how many differ, `diffs` the first 100 as JSON `[path, engine, server]`. It is a table of its own
because older checkouts insert 12 positional values into `record_checks`. Both rows of a record are written in one
transaction; a play that raised has no `record_deep` row.

A record is played when it has no `record_checks` row for this engine and pack, or a row that is not `error` and no
`record_deep` row. A later harvest that raises today's version only changes the label `no` or `unverifiable`
(`records.verdict_of`), so `refresh_labels` rewrites it in place and nothing is replayed.

Order: by record id, or with `--order cover` first the records of a greedy cover (every mode, server version, backstage
flag, team count, hero, pet, subordinate and artifact of the records in scope at least once), then the rest by the
SHA-256 of their id, a fixed shuffle: a stopped run is a cover plus a sample. `--cover-only` stops after the cover.
`--shard I/N` takes the records whose id hash falls in shard I of N, so N processes share the store's records.

The whole store: `all` runs, for one pack after the other (`gamelab.packs`: a record reproduces only on the pack of its
version), N `check` processes with that pack's work folder, each on its shard in cover order, and prints one total
with each record counted on its own pack. Every record commits by itself, so the same command resumes a stopped run.
A child's output goes to WORK/logs/record_deep/. Exit 0 when no pack was missing and every child exited 0, else 1.
`summary` prints the total only and opens the store read-only.

shortcut: `most common differing numbers` counts the stored diffs, at most the first 100 of a record.

Printed output holds counts only: no record ID, no uid.
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from gamelab import hotfix, packs  # noqa: E402
from gamelab.paths import InsideRepoError, ensure_outside_repo, hotupdate_work_dir, work_dir  # noqa: E402
from tools import capture_coverage, history, records, replay_all  # noqa: E402
from tools import replay_battles as rb  # noqa: E402

TREE = Path(__file__).resolve().parent.parent

SCHEMA = """
CREATE TABLE IF NOT EXISTS record_deep (record_id, engine_digest, pack_hash, leaves, differ, diffs,
  PRIMARY KEY (record_id, engine_digest, pack_hash));
"""
DIFF_CAP = 100
TOP_PATHS = 5
MAX_PROCESSES = 64


def open_store(path=None):
    """`records.open_store` with the `record_deep` table added."""
    st = records.open_store(path)
    try:
        st.db.executescript(SCHEMA)
    except BaseException:
        st.close()
        raise
    return st


def today_version(db):
    """Today's battle-server version, by the rule of `records.check`: the account's own highest, else the store's."""
    row = db.execute("SELECT value FROM record_meta WHERE key='max_bt_version'").fetchone()
    if row is not None:
        return int(row[0])
    return db.execute("SELECT MAX(bt_version) FROM records").fetchone()[0] or 0


def refresh_labels(db, digest, pack, top):
    """Bring the (digest, pack) rows made against another top version to `top` without a replay; returns how many."""
    return db.execute(
        "UPDATE record_checks SET max_version = ?1, same_version = (bt_version IS ?1), verdict = CASE"
        " WHEN verdict NOT IN ('no', 'unverifiable') THEN verdict WHEN bt_version IS ?1 THEN 'no'"
        " ELSE 'unverifiable' END WHERE engine_digest = ?2"
        " AND pack_hash = CASE bt_version WHEN ?3 THEN ?4 ELSE ?5 END AND max_version IS NOT ?1",
        (top, digest, *records.of_pack(pack))).rowcount


def _in_versions(versions):
    """(SQL condition on `r.bt_version`, its parameters); always true without `versions`."""
    vs = sorted(set(versions)) if versions else []
    return (f"r.bt_version IN ({','.join('?' * len(vs))})" if vs else "1"), vs


def select(db, digest, pack, rerun=False, versions=None):
    """The records to play, by record_id: (record_id, bt_version, blob, mode, backstage, teams, units, artifact_id).
    `blob` is the key into `blobs`, so a long run does not hold every record's bytes."""
    vf, vs = _in_versions(versions)
    pack = records.of_pack(pack)
    return db.execute(
        "SELECT r.record_id, r.bt_version, r.blob, r.mode, r.backstage, r.teams, r.units, r.artifact_id"
        " FROM records r JOIN blobs b ON b.sha256 = r.blob"
        f" LEFT JOIN record_checks c ON c.record_id = r.record_id AND c.engine_digest = ? AND c.pack_hash = {records.PACK_OF}"
        f" LEFT JOIN record_deep d ON d.record_id = r.record_id AND d.engine_digest = ? AND d.pack_hash = {records.PACK_OF}"
        f" WHERE {vf}" + ("" if rerun else " AND (c.record_id IS NULL OR (c.verdict <> 'error' AND d.record_id IS NULL))")
        + " ORDER BY r.record_id", (digest, *pack, digest, *pack, *vs)).fetchall()


def _id_hash(record_id):
    return hashlib.sha256(str(record_id).encode()).hexdigest()


def shard_of(record_id, n):
    return int(_id_hash(record_id)[:8], 16) % n


def things(mode, bt_version, backstage, teams, units, artifact_id):
    """What a record exercises, as a frozenset of (kind, value)."""
    out = {("mode", mode), ("version", bt_version), ("backstage", backstage), ("teams", teams)}
    out |= {(u[0], u[1]) for u in json.loads(units)}
    if artifact_id:
        out.add(("artifact", artifact_id))
    return frozenset(out)


def cover_order(things_by_id):
    """(cover, rest): a greedy cover of every thing, most new things first (the smallest id on a tie), then every other
    id in hash order."""
    left, todo, cover = set().union(*things_by_id.values()), dict(things_by_id), []
    while left:
        best = min(todo, key=lambda i: (-len(todo[i] & left), i))
        cover.append(best)
        left -= todo.pop(best)
    return cover, sorted(todo, key=lambda i: (_id_hash(i), i))


def _storable(v):
    return type(v).__name__ if isinstance(v, (dict, list, tuple)) else v


def _write(db, deep, row):
    """The `record_deep` row (`deep` None: remove it) and the `record_checks` row of one record, in one transaction."""
    db.execute("BEGIN IMMEDIATE")
    try:
        if deep is None:
            db.execute("DELETE FROM record_deep WHERE record_id = ? AND engine_digest = ? AND pack_hash = ?", row[:3])
        else:
            db.execute("INSERT OR REPLACE INTO record_deep (record_id, engine_digest, pack_hash, leaves, differ, diffs)"
                       " VALUES (?,?,?,?,?,?)", row[:3] + deep)
        db.execute("INSERT OR REPLACE INTO record_checks (record_id, engine_digest, pack_hash, verdict, bt_version,"
                   " max_version, same_version, engine_version, result, damage, battle_secs, error)"
                   " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", row)
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def check(store, record_cls, msg_cls, play, shape, digest, pack, rerun=False, versions=None, order="id",
          cover_only=False, shard=None):
    """Play the selected records through `play(BtMsg) -> BtOutput dict` (raises on a host error) and store both
    verdicts; `shape(BtOutput) -> dict` puts the server's message in the engine's shape (`host.lua_shape`).
    `versions` and `shard` ((i, n), i from 1) set the scope. With `order` "cover" or `cover_only` the cover is computed
    over the whole scope, played or not. Returns {"records": in scope, "played", "already": in scope and not selected,
    "cover": records in the cover, "things": what they cover} (the last two None in id order)."""
    db, pack = store.db, records.of_pack(pack)
    top = today_version(db)
    refresh_labels(db, digest, pack, top)
    vf, vs = _in_versions(versions)
    mine = lambda rid: shard is None or shard_of(rid, shard[1]) == shard[0] - 1  # noqa: E731
    scope = [r for r in db.execute("SELECT r.record_id, r.mode, r.bt_version, r.backstage, r.teams, r.units,"
                                   f" r.artifact_id FROM records r WHERE {vf}", vs) if mine(r[0])]
    todo = [r for r in select(db, digest, pack, rerun, versions) if mine(r[0])]
    cnt = {"records": len(scope), "played": 0, "already": len(scope) - len(todo), "cover": None, "things": None}
    if order == "cover" or cover_only:
        by_id = {r[0]: things(*r[1:]) for r in scope}
        cover, rest = cover_order(by_id)
        cnt["cover"], cnt["things"] = len(cover), len(set().union(*by_id.values()))
        rows = {r[0]: r for r in todo}
        todo = [rows[i] for i in cover + ([] if cover_only else rest) if i in rows]
    for rid, ver, blob, *_ in todo:
        rec = record_cls.FromString(db.execute("SELECT data FROM blobs WHERE sha256 = ?", (blob,)).fetchone()[0])
        want = rb.outcome_of_proto(rec.output)
        try:
            out = records.play_of(play, rb.battle_msg(msg_cls, rec.data, rec.output), pack.mode(ver))
            got, err = rb.outcome_of_engine(out), None
            leaves, diffs = rb.deep_diffs(out, shape(rec.output))
            deep = (leaves, len(diffs),
                    history.canon([[p, _storable(e), _storable(s)] for p, e, s in diffs[:DIFF_CAP]]))
        except Exception as e:
            out = got = deep = None
            err = (f"{type(e).__name__}: {e}")[:500]
        same = int(ver == top)
        _write(db, deep, (rid, digest, pack.of(ver), records.verdict_of(got, want, bool(same)), ver, top, same,
                          out.get("btSvrVersion", 0) if out else None, *(got[:3] if got else (None,) * 3), err))
        cnt["played"] += 1
    return cnt


def _tally(store, digest, pack, versions=None):
    """`summary` with every differing path in `paths` (a Counter). One query, so the counts agree during a run."""
    vf, vs = _in_versions(versions)
    s = {"records": 0, "verdicts": dict.fromkeys(records.VERDICTS, 0), "equal": 0, "differ": 0, "differ_exact": 0,
         "not_compared": 0, "by_mode": {}, "by_version": {}, "paths": Counter(), "label": [0, 0]}
    engines, pack = set(), records.of_pack(pack)
    for mode, ver, verdict, engine, differ, diffs in store.db.execute(
            "SELECT r.mode, r.bt_version, c.verdict, c.engine_version, d.differ, d.diffs FROM records r"
            f" LEFT JOIN record_checks c ON c.record_id = r.record_id AND c.engine_digest = ? AND c.pack_hash = {records.PACK_OF}"
            f" LEFT JOIN record_deep d ON d.record_id = r.record_id AND d.engine_digest = ? AND d.pack_hash = {records.PACK_OF}"
            f" WHERE {vf}", (digest, *pack, digest, *pack, *vs)):
        s["records"] += 1
        if verdict is not None:
            s["verdicts"][verdict] += 1
        if engine is not None:
            engines.add(engine)
            s["label"][0] += engine == ver
            s["label"][1] += 1
        if differ is None:
            s["not_compared"] += 1
            continue
        s["equal" if differ == 0 else "differ"] += 1
        s["differ_exact"] += differ > 0 and verdict == "exact"
        for key, k in (("by_mode", mode), ("by_version", ver)):
            row = s[key].setdefault(k, [0, 0])
            row[0] += differ == 0
            row[1] += 1
        s["paths"].update({re.sub(r"\[\d+\]", "[]", d[0]) for d in json.loads(diffs)})
    for key in ("by_mode", "by_version"):
        s[key] = dict(sorted(s[key].items()))
    s["engine_versions"] = sorted(engines)
    return s


def _top(paths):
    return [[p, n] for p, n in sorted(paths.items(), key=lambda x: (-x[1], x[0]))[:TOP_PATHS]]


def summary(store, digest, pack, versions=None):
    """Counts over the stored records (of `versions`) and their rows of (digest, pack). `by_mode` and `by_version` hold
    [equal, compared], only for what has a compared record; `label` [rows whose engine version is the record's, rows
    with an engine version]; `paths` the most common differing numbers, each once per record."""
    s = _tally(store, digest, pack, versions)
    return {**s, "paths": _top(s["paths"])}


def _join(items):
    return ", ".join(items) or "none"


def _paths_line(paths):
    return "most common differing numbers: " + _join(f"{p} in {n} records" for p, n in paths)


def lines(s):
    m = s["records"]
    pairs = lambda d: _join(f"{k}: {a} of {b}" for k, (a, b) in d.items())  # noqa: E731
    return ["checked: " + ", ".join(f"{v} {s['verdicts'][v]}" for v in records.VERDICTS)
            + f"; sum {sum(s['verdicts'].values())} of {m} stored records",
            f"every number: {s['equal']} of {m} stored records equal; {s['differ']} differ "
            f"({s['differ_exact']} of them exact); {s['not_compared']} not compared",
            "every number by mode: " + pairs(s["by_mode"]),
            "every number by server version: " + pairs(s["by_version"]),
            _paths_line(s["paths"]),
            f"version label: engine {_join(map(str, s['engine_versions']))}; equal {s['label'][0]} of {s['label'][1]}"]


def _player(host):
    """`play` for `check` on one hosted runtime for each hotfix mode, a new one after a play raised (as
    `records.run_check`)."""
    box = {}

    def play(m, mode="off"):
        if mode not in box:
            lua = host.new_runtime(hotfix=mode)
            host.load(lua)
            box[mode] = lua
        try:
            return host.run(box[mode], host.lua_shape(m))
        except Exception:  # a Lua error leaves the engine mid-battle
            box.pop(mode, None)
            raise
    return play


def _print_counts(cnt):
    for k in ("records", "played", "already"):
        print(f"{k}: {cnt[k]}")


def run_check(args):
    if not os.environ.get("GAMELAB_WORK_DIR"):
        hot = hotupdate_work_dir()
        if hot.is_dir():
            os.environ["GAMELAB_WORK_DIR"] = str(hot)
    if args.dir:
        os.environ[history.HISTORY_ENV] = args.dir
    from gamelab.sim import host
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    if not (history.history_dir(cli=True) / "battles.db").is_file():  # nothing stored: do not create it
        _print_counts(dict.fromkeys(("records", "played", "already"), 0))
        return 0
    from google.protobuf import message_factory
    pool = host.pool()
    get = lambda n: message_factory.GetMessageClass(pool.FindMessageTypeByName(n))  # noqa: E731
    with open_store() as store:
        if args.bt_version:
            have = [r[0] for r in store.db.execute("SELECT DISTINCT bt_version FROM records ORDER BY 1")]
            absent = sorted(set(args.bt_version) - set(have))
            if absent:
                sys.exit(f"no stored record of bt_version {absent}; stored: {have}")
        digest, pack = history.engine_digest(), hotfix.versions(work_dir())
        cnt = check(store, get("msg.BtRecord"), get("msg.BtMsg"), _player(host), host.lua_shape, digest, pack,
                    args.rerun, args.bt_version, args.order or "id", args.cover_only, args.shard)
        _print_counts(cnt)
        if cnt["cover"] is not None:
            print(f"cover: {cnt['cover']} records cover {cnt['things']} things")
        print("\n".join(lines(summary(store, digest, pack, args.bt_version))))
    return 0


def packs_of(db, work):
    """{pack name: sorted bt_versions} of the stored records, on the packs of the main work folder `work`."""
    out = {}
    for (v,) in db.execute("SELECT DISTINCT bt_version FROM records ORDER BY 1"):
        out.setdefault(packs.pack_of(v, work), []).append(v)
    return out


def _run_child(job):
    _, folder, argv, log = job
    with open(log, "w", encoding="utf-8", newline="\n") as f:
        return subprocess.run([sys.executable, "-m", "tools.record_deep", *argv], cwd=TREE, stdout=f,
                              stderr=subprocess.STDOUT, env=dict(os.environ, GAMELAB_WORK_DIR=str(folder))).returncode


def run_children(jobs):
    """Run [(pack, folder, argv, log path)] side by side; exit codes in job order."""
    with ThreadPoolExecutor(max_workers=max(1, len(jobs))) as ex:
        return list(ex.map(_run_child, jobs))


def _open_read_only(hist):
    """The store opened read-only (as `records._read_formations`). A missing file, or a table an older checkout never made,
    reads as empty: it is made in memory or as a temporary table, never in the file."""
    path = Path(hist) / "battles.db"
    con = (sqlite3.connect(f"file:{quote(str(path))}?mode=ro", uri=True, timeout=60) if path.is_file()
           else sqlite3.connect(":memory:"))
    try:
        model = sqlite3.connect(":memory:")
        model.executescript(records.SCHEMA + SCHEMA)
        have = {n for (n,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        for name, sql in model.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'"):
            if name not in have:
                con.execute(sql.replace("CREATE TABLE", "CREATE TEMP TABLE", 1))
        model.close()
    except BaseException:
        con.close()
        raise
    return SimpleNamespace(db=con, close=con.close)


def total_lines(store, work):
    """The totals over the whole store, each record counted on the rows of its own pack."""
    digest, by_pack = history.engine_digest(), packs_of(store.db, work)
    out, m, exact, equal, differ, differ_exact, checked = [f"engine {digest}"], 0, 0, 0, 0, 0, 0
    label, modes, versions, paths = [0, 0], Counter(), Counter(), Counter()
    for name in packs.names(work):
        if name not in by_pack:
            continue
        pack = hotfix.versions(packs.folder(name, work))
        s = _tally(store, digest, pack, by_pack[name])
        done = sum(s["verdicts"].values())
        out.append(f"pack {name} {pack.plain or 'no-manifest'}: exact {s['verdicts']['exact']} of {s['records']}; every number "
                   f"{s['equal']} of {s['records']}; not checked {s['records'] - done}")
        m += s["records"]
        exact += s["verdicts"]["exact"]
        equal += s["equal"]
        differ += s["differ"]
        differ_exact += s["differ_exact"]
        checked += done
        label = [a + b for a, b in zip(label, s["label"])]
        for cnt, key in ((modes, "by_mode"), (versions, "by_version")):
            cnt.update({k: n - a for k, (a, n) in s[key].items() if n > a})
        paths += s["paths"]
    where = "".join(f"; by {name}: " + ", ".join(f"{k}: {n}" for k, n in sorted(cnt.items(), key=lambda x: (-x[1], -x[0])))
                    for name, cnt in (("mode", modes), ("server version", versions)) if cnt)
    return out + [f"{exact} of {m} stored records reproduce exactly",
                  f"{equal} of {m} stored records equal in every number",
                  f"differ {differ} ({differ_exact} of them exact){where}",
                  _paths_line(_top(paths)),
                  f"checked {checked} of {m} on this engine; not checked {m - checked}",
                  f"version label: equal {label[0]} of {label[1]}"]


def run_store(args):
    """`all` and `summary`."""
    work = Path(os.path.abspath(args.work)) if args.work else capture_coverage.main_work()
    if not work.is_dir():
        sys.exit("record_deep: the work folder is not a folder")
    # an explicit --work names its own history folder; without it the usual rule (GAMELAB_HISTORY_DIR) holds
    hist = history.history_dir(args.dir or (None if not args.work and os.environ.get(history.HISTORY_ENV)
                                            else work / "history"))
    ok = True
    if args.cmd == "all":
        store = _open_read_only(hist)
        try:
            by_pack = packs_of(store.db, work)
            count = Counter(packs.pack_of(v, work) for (v,) in store.db.execute("SELECT bt_version FROM records"))
        finally:
            store.close()  # not held during the run
        for name in packs.names(work):
            if name not in by_pack:
                continue
            folder, k = packs.folder(name, work), count[name]
            if not packs.available(folder):
                print(f"pack {name}: MISSING ({replay_all.where(name)}); {k} stored records not checked", flush=True)
                ok = False
                continue
            n = min(args.jobs, k)
            print(f"pack {name}: {k} stored records, {n} processes", flush=True)
            logs = ensure_outside_repo(work / "logs" / "record_deep")
            logs.mkdir(parents=True, exist_ok=True)
            versions = [x for v in by_pack[name] for x in ("--bt-version", str(v))]
            flags = ["--cover-only"] * args.cover_only + ["--rerun"] * args.rerun
            jobs = [(name, folder, ["--dir", str(hist), "check", "--order", "cover", "--shard", f"{i}/{n}", *versions,
                                    *flags], logs / f"{name}-{i}of{n}.log") for i in range(1, n + 1)]
            for i, rc in enumerate(run_children(jobs), 1):
                if rc != 0:
                    ok = False
                    print(f"pack {name} shard {i}/{n}: exit {rc} (log {name}-{i}of{n}.log)", flush=True)
    store = _open_read_only(hist)
    try:
        print("\n".join(total_lines(store, work)))
    finally:
        store.close()
    return 0 if ok else 1


def _jobs(text):
    if not re.fullmatch(r"[0-9]+", text) or not 1 <= int(text) <= MAX_PROCESSES:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number from 1 to {MAX_PROCESSES}")
    return int(text)


def _shard(text):
    m = re.fullmatch(r"([0-9]+)/([0-9]+)", text)
    i, n = map(int, m.groups()) if m else (0, 0)
    if not 1 <= i <= n <= MAX_PROCESSES:
        raise argparse.ArgumentTypeError(f"{text!r} is not I/N with 1 <= I <= N <= {MAX_PROCESSES}")
    return i, n


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dir", help="history folder (default: GAMELAB_HISTORY_DIR, else <work>/history)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    ck = sub.add_parser("check", help="replay stored records in the hosted engine and compare every number")
    ck.add_argument("--rerun", action="store_true", help="play records that already have their rows, replacing them")
    ck.add_argument("--bt-version", type=int, action="append", metavar="V",
                    help="only the records of this bt_version (repeatable)")
    ck.add_argument("--order", choices=("id", "cover"), help="id (default), or a cover of every mode, version, hero, "
                                                             "pet and artifact first and then a fixed shuffle")
    ck.add_argument("--cover-only", action="store_true", help="play the cover's records only")
    ck.add_argument("--shard", type=_shard, metavar="I/N", help="only the records of shard I of N")
    al = sub.add_parser("all", help="check every stored record on the pack of its version, then print the totals")
    al.add_argument("--jobs", type=_jobs, default=1, metavar="N", help="processes per pack (default 1)")
    al.add_argument("--cover-only", action="store_true", help="play each shard's cover only")
    al.add_argument("--rerun", action="store_true", help="play records that already have their rows, replacing them")
    sm = sub.add_parser("summary", help="print the totals only (read-only)")
    for p in (al, sm):
        p.add_argument("--work", help="the main work folder (default: beside the checkout)")
    args = ap.parse_args(argv)
    if args.cmd == "check" and args.cover_only and args.order == "id":
        ck.error("--cover-only needs the cover order, not --order id")
    try:
        return run_check(args) if args.cmd == "check" else run_store(args)
    except InsideRepoError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    sys.exit(main())
