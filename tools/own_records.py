"""What our own simulator makes of the account's own battles, as the server recorded them (OPT-74).

    .venv/bin/python -m tools.own_records                               every own record, through the hosted engine
    .venv/bin/python -m tools.own_records --module megaBoss
    .venv/bin/python -m tools.primal back-test CAPTURES --records       our own input for the Primal Lord ones

Why: `tools.fetch_records run --own` stores the server's records of the account's own battles (`records`, `blobs` and
`own_records` of the battle store). A search that promises another damage than the live battle gave can be wrong in the
engine or in the input it builds, and these two commands tell the two apart:

- the reader runs the record's own input (`replay_battles.battle_msg`, with the startup hotfix of its version label)
  and compares result, damage, seconds and rounds with the server's. One line per record: module, mode, group, seed,
  rounds, heroes per round, result, damage and the verdict. Exit 0 when every record is equal, 1 when one is not, 2
  when nothing is stored.
- `rebuild` builds the input from a login instead, as the Primal Lord search does (`primal.account_state`,
  `primal.play_recorded`), for the login nearest in time to the battle, before or after it. When the login's rows of the
  five heroes are not the record's, it plays a second time with the record's rows in the login's place. "differs", then
  "equal with the record's hero rows" means that the login is too old or too new, and nothing else is wrong.

Neither prints a uid, a name or a record id. Runs on the hot-update pack (`GAMELAB_WORK_DIR` is chosen here).
"""
import argparse
import sqlite3
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools import history, replay_battles  # noqa: E402


def stored(db, module=None):
    """[(module, version label, blob)] of the stored own records, oldest first; [] without the table."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name = 'own_records'").fetchone():
        return []
    return db.execute("SELECT o.module, r.bt_version, b.data FROM own_records o JOIN records r USING (record_id) "
                      "JOIN blobs b ON b.sha256 = r.blob WHERE ?1 IS NULL OR o.module = ?1 ORDER BY o.module, r.ts, r.record_id",
                      (module,)).fetchall()


def open_db():
    """The battle store, read-only; None when there is none."""
    path = history.history_dir(cli=True) / "battles.db"
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True) if path.is_file() else None


def parse(rows, pool):
    """[(module, version label, msg.BtRecord)] of `stored` rows."""
    from google.protobuf import message_factory
    cls = message_factory.GetMessageClass(pool.FindMessageTypeByName("msg.BtRecord"))
    return [(m, v, cls.FromString(b)) for m, v, b in rows]


def replay(rec, run):
    """"equal", "differs" or "host failed" of one record: `run(rec)` gives the engine's output."""
    try:
        got = replay_battles.outcome_of_engine(run(rec))
    except RuntimeError:     # lua errors are RuntimeErrors (`host.new_runtime`)
        return "host failed"
    return "equal" if got == replay_battles.outcome_of_proto(rec.output) else "differs"


def line(module, rec, verdict):
    size = [sum(u.unitKey.WhichOneof("body") == "player" for u in getattr(r.Input, "self").slotUnits)
            for r in rec.output.rounds]
    return (f"  {module} mode {rec.data.mode} group {rec.data.groupID} seed {rec.data.seed}: {len(size)} round"
            f"{'' if len(size) == 1 else 's'} of {'/'.join(map(str, size))} heroes, result {rec.output.result}, damage "
            f"{rec.output.damage}, engine {verdict}")


def nearest(logins, uid, ms):
    """The login row of `lineup.scan_captures` of `uid` nearest in time to `ms` (the later one on a tie), or None."""
    return min((r for r in logins if r[3].uid == uid), key=lambda r: (abs(r[0] - ms), -r[0]), default=None)


def scan(dirs, pool, key):
    """(login rows, template rows, folders left out): `lineup.scan_captures` folder by folder, because it stops on a
    stream that it cannot read, and a fetch session that was cut off must not hide the others."""
    from tools import lineup
    logins, templates, bad = [], [], 0
    for k, d in enumerate(dirs):
        try:
            ls, ts = lineup.scan_captures([str(d)], pool, key)[:2]
        except Exception:
            bad += 1
            continue
        logins += [(ms, (k, i), *rest) for ms, i, *rest in ls]
        templates += [(ms, (k, i), *rest) for ms, i, *rest in ts]
    return logins, templates, bad


def rebuild(records, dirs, pool, key, cfg, out=print):
    """Play every mode-36 record of `records` ([BtRecord]) on our own input (the module docstring). Prints a line each and
    a count; returns (records, equal on the login alone, equal with the record's hero rows, boss HP input equal)."""
    from tools import modes, primal
    logins, templates, bad = scan(dirs if records else [], pool, key)
    if bad:
        out(f"  {bad} of {len(dirs)} folders left out: a stream that cannot be read")
    hp = {b["group"]: b["hp_max"] for b in primal.read_config(cfg)["bosses"].values()} if records else {}
    alone = swapped = same_hp = left = 0
    for rec in records:
        me, ms = getattr(rec.data, "self").players[0], rec.ts * 1000 if rec.ts < 10 ** 11 else rec.ts
        head = f"  group {rec.data.groupID} seed {rec.data.seed}:"
        login = nearest(logins, me.uid, ms)
        template = primal.account_at(logins, templates, me.uid, ms)[1]
        if login is None or template is None or not hp.get(rec.data.groupID):
            left += 1
            out(f"{head} not rebuilt: no {'login' if login is None else 'template' if template is None else 'boss'}")
            continue
        with modes.quiet():
            state = primal.account_state(login, template)
        rows = {h.tid: h.SerializeToString() for h in me.heroes}
        other = sum(state[2].get(t) != b for t, b in rows.items())
        verdict, equal, hp_equal, failed = primal.play_recorded(state, cfg, rec.data, rec.output, hp[rec.data.groupID])
        text = f"{head} login {abs(login[0] - ms) / 3600000:.1f} h {'before' if login[0] <= ms else 'after'}, {other} of " \
               f"{len(rows)} hero rows differ: "
        fixed = equal
        left += verdict != "ok"
        text += verdict if verdict != "ok" else "host failed" if failed else "damage equal" if equal else "damage differs"
        if other and not equal:
            v, fixed, hp_equal, _ = primal.play_recorded((state[0], state[1], {**state[2], **rows}, state[3]), cfg, rec.data,
                                                         rec.output, hp[rec.data.groupID])
            text += f", {'equal' if fixed else 'differs' if v == 'ok' else v} with the record's hero rows"
        alone, swapped, same_hp = alone + equal, swapped + fixed, same_hp + hp_equal
        out(text + f"; boss HP input {'equal' if hp_equal else 'differs'}")
    out(f"own records rebuilt with the server's damage: {alone} of {len(records)} from the nearest login, {swapped} of "
        f"{len(records)} with the record's hero rows; boss HP input equal {same_hp} of {len(records)}"
        + (f"; not rebuilt {left}" if left else ""))
    return len(records), alone, swapped, same_hp


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.own_records", description=__doc__.splitlines()[0])
    ap.add_argument("--module", help="only the records of this module (megaBoss, dreamBoss, ...)")
    args = ap.parse_args(argv)
    db = open_db()     # the store lies in the main work folder: found before the pack is chosen
    rows = stored(db, args.module) if db else []
    if not rows:
        print("own_records: no own record stored; fetch them with tools.fetch_records run --own", file=sys.stderr)
        return 2
    from gamelab import hotfix
    from gamelab.paths import work_dir
    from gamelab.sim import host
    from google.protobuf import message_factory
    from tools import mode_smoke, records
    mode_smoke.use_hotupdate_pack()
    pool, versions, boxes = host.pool(), records.of_pack(hotfix.versions(work_dir())), {}
    msg = message_factory.GetMessageClass(pool.FindMessageTypeByName("msg.BtMsg"))
    equal = 0
    recs = parse(rows, pool)
    for module, version, rec in recs:
        mode = versions.mode(version)

        def run(r, mode=mode):
            if mode not in boxes:
                boxes[mode] = host.new_runtime(hotfix=mode)
                host.load(boxes[mode])
            return host.run(boxes[mode], host.lua_shape(replay_battles.battle_msg(msg, r.data, r.output)))
        verdict = replay(rec, run)
        if verdict == "host failed":
            boxes.pop(mode, None)     # a runtime that failed is not used again
        equal += verdict == "equal"
        print(line(module, rec, verdict), flush=True)
    print(f"own records equal in the engine: {equal} of {len(recs)}")
    return 0 if equal == len(recs) else 1


if __name__ == "__main__":
    sys.exit(main())
