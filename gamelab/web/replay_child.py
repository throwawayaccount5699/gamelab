"""One replay in its own process: `python -m gamelab.web.replay_child --history DIR --out PATH KEY ...` (WEB-1 step 8).

Why a process: the hosted engine is module state (`tools.lineup._W`, one pack per process in `gamelab.sim.host`), a Lua
error leaves it mid-battle, and it prints about 200 lines a battle on fd 1. The parent sets GAMELAB_WORK_DIR to the
pack folder of the rows' `pack_hash`. This child sends fd 1 to /dev/null, reads the rows of the given battle keys from
the history store opened `mode=ro` (`history_replay._COLS` plus `seed`), plays them with `history_replay.replay` (the
path `tools.recheck` uses) and writes to PATH

    {"engine_digest", "pack_hash", "battles": [{"key", "seed", "kind", "stored", "new", "detail"}]}

`kind`: `same`, `differ` or `result` (replayed), `hash differs`, `raises`, `not rebuilt`, `not logged`, `other pack` (the
row's pack is not this process's pack: not played) or `no such battle`. A stored error row that errors the same way is
`same` (as tools/recheck.py); another error is `raises`. `stored` and `new` are {result, damage, battle_secs} or None.
Nothing is written to the store or the work folder but PATH.
"""
import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

KINDS = {"same error": "same", "other error": "raises"}


def play(db, keys, pack, replay=None):
    """The `battles` list for `keys`. `replay(store, rows)` defaults to tools.history_replay.replay."""
    from tools.history_replay import _COLS
    if replay is None:
        from tools.history_replay import replay
    from types import SimpleNamespace
    cur = db.execute(f"SELECT {_COLS}, seed FROM battles WHERE battle_key IN ({','.join('?' * len(keys))})", keys)
    names = [c[0] for c in cur.description]
    rows = {r[0]: dict(zip(names, r)) for r in cur}
    out, todo = [], []
    for k in keys:
        r = rows.get(k)
        if r is None:
            out.append({"key": k, "seed": None, "kind": "no such battle", "stored": None, "new": None, "detail": None})
        elif r["pack_hash"] != pack:
            out.append(_entry(r, "other pack", None, None))
        else:
            todo.append(r)
    if todo:
        for row, kind, detail, line in replay(SimpleNamespace(db=db), todo):
            out.append(_entry(row, KINDS.get(kind, kind), detail, line))
    return out


def _outcome(x):
    return None if x is None else {"result": x.get("result"), "damage": x.get("damage"), "battle_secs": x.get("battle_secs")}


def _entry(row, kind, detail, line):
    return {"key": row["battle_key"], "seed": row["seed"], "kind": kind, "stored": _outcome(row),
            "new": _outcome(line), "detail": None if detail is None else str(detail)[:300]}


def main(argv=None):
    ap = argparse.ArgumentParser(prog="gamelab.web.replay_child")
    ap.add_argument("--history", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("keys", nargs="+")
    args = ap.parse_args(argv)
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    os.close(null)
    from tools import history, lineup
    path = Path(args.history) / "battles.db"
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    try:
        pack = lineup.pack_hash()
        battles = play(db, sorted(set(args.keys)), pack)
    finally:
        db.close()
    doc = {"engine_digest": history.engine_digest(), "pack_hash": pack, "battles": battles}
    with open(args.out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(doc, f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
