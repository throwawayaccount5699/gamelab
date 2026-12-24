"""Replay logged battles of the history store and count how they come out (SIM-9 step 2).

    .venv/bin/python -m tools.history_replay [--dir DIR] [--sample N | --key PREFIX ...] [--verbose]

Why: 48 rows of `<history>/battles.db` have `result IS NULL` and an `error` text (the hosted engine raised on a
`[battleBug]` log, READ IN CODE tools/lineup.py `_play`: the `except` branch logs `f"{type(e).__name__}: {e}"`). SIM-9
adds engine rules for those; to measure them the rows must be replayed as they were played, and the rows with a result
replayed too, to show the rules change nothing else. This tool rebuilds each selected row with `history.rebuild`,
plays it through `lineup._init` and `lineup._play` into a scratch spool (never the store), and compares the one
`battle` line that comes out with the row. It writes nothing but that scratch folder: the store is opened read-only
(sqlite URI `mode=ro`), the work folder is not written.

Selection: every row with `result IS NULL` (default); `--sample N` instead the first N rows with a result, ordered by
`battle_key` (no `random`); `--key PREFIX` (repeatable) rows by key prefix, each of which must match exactly one row.
A row whose `pack_hash` is not this work folder's `lineup.pack_hash()` is counted "other pack" and not played: set
`GAMELAB_WORK_DIR` to the folder whose decoded pack made it.

Verdicts: a row that does not rebuild (a missing blob, a template the code rejects) is `not rebuilt`; a replay that
logs no battle line, or several, is `not logged`; a replayed input hash that differs from the stored one is
`hash differs` and nothing else. An error row is then `result` (the engine now returns one), `same error` or
`other error`; a result row is `same` (result, damage and battle_secs equal), `differ` or `raises`.

Output is counts only (no uid, no hero IDs, no error text) unless `--verbose`. Exit 0 only when every selected row of
this pack rebuilt to its hash and was `result` or `same` (no selected row at all counts as that); 1 when any row fails
or all selected rows are of another pack; 2 for a usage error or a missing store.
"""
import argparse
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from gamelab.paths import work_dir
from tools import history, lineup
from tools.modes import quiet

_COLS = "battle_key, input_hash, pack_hash, result, damage, battle_secs, error, data_blob, team_blob, ults"
_OK = ("result", "same")


def _positive(text):
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return n


def _select(db, args, pack):
    """The selected rows (dicts); raises ValueError for a `--key` that does not match exactly one row."""
    def rows(where, params=(), tail=""):
        cur = db.execute(f"SELECT {_COLS} FROM battles {where} {tail}", params)
        names = [c[0] for c in cur.description]
        return [dict(zip(names, r)) for r in cur.fetchall()]
    if args.key:
        out = []
        for prefix in args.key:
            esc = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            got = rows("WHERE battle_key LIKE ? ESCAPE '\\'", (esc + "%",))
            if len(got) != 1:
                raise ValueError(f"--key {prefix}: matches {len(got)} rows, expected exactly 1")
            out += got
        return out
    if args.sample:
        return rows("WHERE result IS NOT NULL AND pack_hash=?", (pack,), f"ORDER BY battle_key LIMIT {int(args.sample)}")
    return rows("WHERE result IS NULL", (), "ORDER BY battle_key")


def _verdict(row, line):
    """(kind, detail) of one replayed row, from its stored columns and the one battle line it produced."""
    if line["input_hash"] != row["input_hash"]:
        return "hash differs", None
    if row["result"] is None:
        if line["result"] is not None:
            return "result", None
        return ("same error" if line["error"] == row["error"] else "other error"), line["error"]
    if line["result"] is None:
        return "raises", line["error"]
    same = (line["result"], line["damage"], line["battle_secs"]) == (row["result"], row["damage"], row["battle_secs"])
    return ("same" if same else "differ"), None


def _lines_after(path, offset):
    if not path.is_file():
        return []
    with open(path, "rb") as f:
        f.seek(offset)
        raw = f.read()
    out = []
    for x in raw.split(b"\n"):
        if x.strip():
            try:
                out.append(json.loads(x.decode("utf-8")))
            except ValueError:
                pass
    return [o for o in out if o.get("k") == "battle"]


def replay(store, rows):
    """Play each row of this pack; returns [(row, kind, detail, line or None)] in play order."""
    return [x[:4] for x in replay_seeds(store, [(row, ()) for row in rows])]


def replay_seeds(store, items):
    """`replay` with fresh seeds (OPT-46). `items` is [(row, seeds)]; returns [(row, kind, detail, line, outcomes)] in
    play order. Each row is replayed as `replay` does (same order, scratch spool, `_init` reused for a team played
    before, same verdict). When that anchor's kind is `same`, `differ` or `result`, each seed of `seeds` is then played
    in the same runtime with the rebuilt task's seed replaced (a seed repeated is played once per occurrence), and
    `outcomes` is [(seed, result, damage)] in seed order. A host error inside `lineup._play` is caught there and gives
    (seed, None, 0) (`_play` returns 0 damage and starts a new runtime); an exception that escapes `_play` records
    (seed, None, None) and forces `_init` before the next battle. For any other kind no seed is played and `outcomes`
    is empty. Nothing is written but the scratch folder."""
    results = []
    key = None
    with tempfile.TemporaryDirectory() as tmp:
        spool = Path(tmp) / "spool" / f"00-{os.getpid()}.jsonl"
        log = {"dir": tmp, "run_id": "00", "source": "replay"}
        try:
            for row, seeds in sorted(items, key=lambda i: (i[0]["data_blob"], i[0]["team_blob"], i[0]["ults"],
                                                           i[0]["battle_key"])):
                try:
                    r = history.rebuild(store, row["battle_key"])
                except Exception as e:  # LookupError for a blob; anything else is a template the code rejects
                    results.append((row, "not rebuilt", f"{type(e).__name__}: {e}", None, []))
                    continue
                try:
                    with quiet():
                        if (row["data_blob"], row["team_blob"], row["ults"]) != key:
                            lineup._init(str(work_dir()), r["data"], r["team"], r["roster"], r["ults"], log=log)
                            key = (row["data_blob"], row["team_blob"], row["ults"])
                        lineup._W["roster"] = r["roster"]
                        offset = spool.stat().st_size if spool.is_file() else 0
                        lineup._play(r["task"])
                except Exception as e:
                    key = None
                    results.append((row, "not logged", f"{type(e).__name__}: {e}", None, []))
                    continue
                lines = _lines_after(spool, offset)
                if len(lines) != 1:
                    results.append((row, "not logged", f"{len(lines)} battle lines", None, []))
                    continue
                kind, detail = _verdict(row, lines[0])
                outcomes = []
                if kind in ("same", "differ", "result"):
                    for seed in seeds:
                        task = r["task"][:4] + (seed,) + r["task"][5:]
                        try:
                            with quiet():
                                if key is None:
                                    lineup._init(str(work_dir()), r["data"], r["team"], r["roster"], r["ults"],
                                                 log=log)
                                    key = (row["data_blob"], row["team_blob"], row["ults"])
                                    lineup._W["roster"] = r["roster"]
                                got = lineup._play(task)
                            outcomes.append((seed, got[3], got[4]))
                        except Exception:
                            key = None
                            outcomes.append((seed, None, None))
                results.append((row, kind, detail, lines[0], outcomes))
        finally:
            lineup._close_log()
    return results


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.history_replay", description="Replay logged battles of the history store")
    ap.add_argument("--dir", help="history folder (default: GAMELAB_HISTORY_DIR, else <work>/history)")
    sel = ap.add_mutually_exclusive_group()
    sel.add_argument("--sample", type=_positive, metavar="N",
                     help="instead of the error rows, the first N rows with a result, ordered by key")
    sel.add_argument("--key", action="append", metavar="PREFIX", help="a row by key prefix (repeatable)")
    ap.add_argument("--verbose", action="store_true", help="also print each row's key prefix, verdict and error text")
    args = ap.parse_args(argv)
    path = history.history_dir(args.dir, cli=True) / "battles.db"
    if not path.is_file():
        print(f"no history store at {path}", file=sys.stderr)
        return 2
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    try:
        pack = lineup.pack_hash()
        try:
            rows = _select(db, args, pack if args.sample else None)
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 2
        mine = [r for r in rows if r["pack_hash"] == pack]
        other = len(rows) - len(mine)
        results = replay(SimpleNamespace(db=db), mine)
    finally:
        db.close()

    kinds = {}
    for _, kind, _, _ in results:
        kinds[kind] = kinds.get(kind, 0) + 1
    rebuilt = sum(1 for _, k, _, line in results if line is not None and k != "hash differs")
    err = [x for x in results if x[0]["result"] is None]
    res = [x for x in results if x[0]["result"] is not None]
    n = lambda xs, k: sum(1 for x in xs if x[1] == k)  # noqa: E731
    wins = sum(1 for _, k, _, line in err if k == "result" and line["result"] == 1)
    print(f"selected rows: {len(rows)} (this pack {len(mine)}, other pack {other})")
    print(f"rebuilt to the stored input hash: {rebuilt} of {len(mine)}")
    bad = {k: kinds.get(k, 0) for k in ("not rebuilt", "not logged", "hash differs")}
    print("not replayed: " + ", ".join(f"{k} {v}" for k, v in bad.items()))
    print(f"error rows that replay to a result: {n(err, 'result')} of {len(err)} (wins {wins}); "
          f"same error {n(err, 'same error')}, other error {n(err, 'other error')}")
    if args.sample or res:
        print(f"result rows that replay to the stored outcome: {n(res, 'same')} of {len(res)} "
              f"(differ {n(res, 'differ')}, raise {n(res, 'raises')})")
    if other:
        print(f"{other} rows were made on another pack and were not played: set GAMELAB_WORK_DIR to the work folder "
              f"whose decoded pack made them")
    if args.verbose:
        for row, kind, detail, _ in results:
            print(f"{row['battle_key'][:12]} {kind}" + (f": {detail}" if detail else ""))
    if rows and not mine:
        return 1
    return 0 if all(k in _OK for _, k, _, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
