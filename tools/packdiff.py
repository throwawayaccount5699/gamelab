"""Do two script packs give the battle engine the same files, and which stored battles does that carry (SIM-20).

    .venv/bin/python -m tools.packdiff key --pack hotupdate [--verify] [--register]
    .venv/bin/python -m tools.packdiff report --a hotupdate --b v125010
    .venv/bin/python -m tools.packdiff carry [--pack hotupdate]
    .venv/bin/python -m tools.packdiff audit --a hotupdate --b WORK/packscope/NAME --sample 20
    .venv/bin/python -m tools.packdiff control --a hotupdate --b v125010 --tid T --sample 5

Why: every stored battle names the pack that played it, so a new pack sets all of them aside, also when it changed
view code only. `gamelab.packscope` gives a pack one key over every entry a battle may read; this command prints it,
compares two packs, and counts the stored battles of the packs with the key of the pack in use.

A pack is a name of `gamelab.packs.names()` or a work folder with `igame/manifest.json`.

- `key` prints the pack's battle key. `--verify` first hashes the files on disk that are in the key: each must equal
  its manifest entry, and no other file may lie beside them (the engine could open it and no key would show it).
  `--register` verifies as well, and only then writes the key into `pack_keys.json` of the history folder. It refuses
  every other pack until the pack in use, `hotupdate`, is registered: the first of equal packs names their battles.
- `report` goes from pack a to pack b: "added" is in b only, "removed" in a only. Its areas split the entries that
  differ outside the left-out classes; the start-up files are told apart when `tools.packtrace scan` has run on both.
  `--names left-out-changed` prints instead the names of the left-out entries that both packs hold with other bytes,
  one a line: the `--entry` arguments of `tools.mix_pkg` for a test pack with the same key. Terminal only.
- `audit` tests the claim "same key, same battle": it replays stored battles of a on b, which has another manifest
  and the same key, and compares result, damage and time with the store. Nothing is played when the keys differ.
  A test pack made for this belongs in `WORK/packscope/NAME`, never in `WORK/packs/`: that folder is in the scope the
  gate compares with the PC (`scripts/pc.py inputs --scope gate`), so one more pack there stops every gate. `audit`
  says so when b is there and is not a pack of `gamelab.packs`.
- `control` tests that the recorder sees a change: with unequal keys it replays on b stored battles of a that field
  hero T, and counts in how many an entry that differs was read (opened, or looked for and absent). An outcome that
  differs is only counted: the packs do differ.

`audit` and `control` take the first battle by key of each team, then each team's second, and so on: battles with a
result, of pack a and this tree's engine digest. They run in a child with GAMELAB_WORK_DIR on b, under
`packtrace.recording`, each battle in a runtime of its own, because a script loads once per runtime and a later battle
would not show the read. Nothing is logged to the store.
- `carry` counts the store's battles (read-only, one scan of the table) for `--pack`, default the pack of
  GAMELAB_WORK_DIR when that is set, else `hotupdate`.

Only `--names` prints entry names; everything else prints counts (docs/data-policy.md).

Exit codes: 0 done (`report`: also when the keys differ), 1 no key for a pack, a failed `--verify`, a table that cannot
be used, or an `audit` or `control` that does not hold or has nothing to play, 2 a usage error or no history store, 3 no readable manifest in the folder.
"""
import argparse
import collections
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from gamelab import packs, packscope
from gamelab.paths import REPO_ROOT, WORK_DIR_ENV, work_dir
from gamelab.sim import host
from tools import compare_pkg, history, history_replay, packtrace

AREAS = ("bundles and schema", "start-up files", "battle scripts", "config", "other")


class NoPack(Exception):
    pass


class NoStore(Exception):
    pass


def entries_of(folder):
    """[(name, sha256 or None)] of the pack in work folder `folder`, as its manifest lists them. Raises NoPack."""
    path = folder / "igame" / "manifest.json"
    try:
        return [(e["name"], e.get("sha256")) for e in json.loads(path.read_text(encoding="utf-8"))["entries"]]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise NoPack(f"no readable manifest at {path} ({type(e).__name__})") from e


def verify(folder, entries):
    """Counter of the pack's files that are in the key: "equal", "differ" and "missing" against `entries`, and
    "unlisted" for a file with no entry (dotfiles apart: no path the engine builds names one)."""
    root, out = folder / "igame", collections.Counter()
    want = {n: sha for n, sha in entries if not packscope.left_out(n)}
    for name, sha in want.items():
        try:
            data = (root / name).read_bytes()
        except OSError:
            out["missing"] += 1
            continue
        out["equal" if hashlib.sha256(data).hexdigest() == sha else "differ"] += 1
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        if (name not in want and name != "manifest.json" and not packscope.left_out(name)
                and not path.name.startswith(".") and path.is_file()):
            out["unlisted"] += 1
    return out


def startup_files(folder):
    """The files the engine found at start-up in the last scan of this pack, or None without one."""
    try:
        path = packtrace.scan_path(packs.manifest_hash(folder))
        return set(json.loads(path.read_text(encoding="utf-8"))["start"]["found"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def area(name, startup=()):
    """The one of AREAS that holds entry `name`."""
    if name == packtrace.SCHEMA or name in {f"Src/{b}.luae" for b in host.BUNDLES}:
        return "bundles and schema"
    if name in startup:
        return "start-up files"
    if name.startswith("Src/Battle/"):
        return "battle scripts"
    return "config" if name.startswith("Config/") else "other"


def cmd_key(args):
    folder = packtrace.pack_folder(args.pack)
    entries = entries_of(folder)
    key, pack = packscope.battle_key(entries), packs.manifest_hash(folder)
    out = sum(1 for n, _ in entries if packscope.left_out(n))
    print(f"pack {pack}: battle key {key} ({len(entries) - out} entries in the key, {out} left out)")
    if args.verify or args.register:
        got = verify(folder, entries)
        print(f"files on disk: {got['equal']} of {len(entries) - out} equal to the manifest; differ {got['differ']}, "
              f"missing {got['missing']}, not in the manifest {got['unlisted']}")
        if got["differ"] or got["missing"] or got["unlisted"]:
            return 1
    if args.register:
        base = history.history_dir(args.dir, cli=True)
        in_use = packs.manifest_hash(packs.folder(packs.DEFAULT, work_dir()))
        new = packscope.register(base, pack, key, in_use)
        print(f"{'registered' if new else 'already registered'}; "
              f"packs with this key: {len(packscope.same(base, pack))}")
    return 0


def cmd_report(args):
    folders = [packtrace.pack_folder(p) for p in (args.a, args.b)]
    a, b = (entries_of(f) for f in folders)
    keys = [packscope.battle_key(e) for e in (a, b)]
    kinds = compare_pkg.compare(dict(a), dict(b))
    if args.names:
        for name, kind in kinds.items():
            if kind == "changed" and packscope.left_out(name):
                print(name)
        return 0
    n = collections.Counter(kinds.values())
    print(f"entries: same {n['same']}, changed {n['changed']}, added {n['added']}, removed {n['removed']}")
    differ = [name for name, kind in kinds.items() if kind != "same"]
    inside = [name for name in differ if not packscope.left_out(name)]
    scans = [startup_files(f) for f in folders]
    both = None not in scans
    per = collections.Counter(area(name, scans[0] | scans[1] if both else ()) for name in inside)
    print(f"differ in the left-out classes: {len(differ) - len(inside)}; outside them: {len(inside)}")
    print("  " + ", ".join(f"{k} {per[k]}" for k in AREAS if both or k != "start-up files")
          + ("" if both else " (start-up files not told apart: no scan of both packs)"))
    count = f"{len(inside)} {'entry differs' if len(inside) == 1 else 'entries differ'}"
    print("same battle key: " + ("yes" if keys[0] == keys[1] else f"no ({count} outside the left-out classes)"))
    return 0


def store_path(args):
    path = history.history_dir(args.dir, cli=True) / "battles.db"
    if not path.is_file():
        raise NoStore(f"no history store at {path}")
    return path


def open_store(path):
    return sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True)


def cmd_carry(args):
    folder = packtrace.pack_folder(args.pack or (work_dir() if os.environ.get(WORK_DIR_ENV) else packs.DEFAULT))
    pack = packs.manifest_hash(folder)
    if not pack:
        raise NoPack(f"no manifest in {folder / 'igame'}")
    store = store_path(args)
    base = store.parent
    equal = packscope.same(base, pack)
    db = open_store(store)
    try:
        per = db.execute("SELECT pack_hash, COUNT(*) FROM battles GROUP BY pack_hash ORDER BY 2 DESC, 1").fetchall()
    finally:
        db.close()
    for h, n in per:
        print(f"  pack {h or '(none)'}: {n:,} {'counts' if h in equal else 'set aside'}")
    total, ours = sum(n for _, n in per), sum(n for h, n in per if h in equal)
    print(f"pack {pack} of folder {folder.name}, packs with its key: {len(equal)}")
    print(f"stored battles {total:,}; of this pack and its equals {ours:,}; set aside {total - ours:,}")
    return 0


def sample(db, pack_hash, engine, n, tid=None):
    """[(battle_key, team_key)] of `n` stored battles with a result, spread over the teams: every team's first by key,
    then every team's second. With `tid`, only battles that field this hero."""
    fields = ("AND EXISTS (SELECT 1 FROM json_each(units) u WHERE json_extract(u.value, '$[0]') = 'hero' "
              "AND json_extract(u.value, '$[1]') = ?) ") if tid is not None else ""
    return db.execute(
        f"SELECT battle_key, team_key FROM (SELECT battle_key, team_key, ROW_NUMBER() OVER (PARTITION BY team_key "
        f"ORDER BY battle_key) nth FROM battles WHERE pack_hash = ? AND engine_digest = ? AND result IS NOT NULL "
        f"{fields}) ORDER BY nth, battle_key LIMIT ?",
        (pack_hash, engine, *(() if tid is None else (tid,)), n)).fetchall()


def replay_here(store, keys):
    """The child of `replay_on`: replays the stored battles `keys` on the pack of GAMELAB_WORK_DIR."""
    entries, rows = {n for n, _ in entries_of(work_dir())}, []
    db = open_store(store)
    try:
        with packtrace.recording() as trace:
            for key in keys:
                cur = db.execute(f"SELECT {history_replay._COLS} FROM battles WHERE battle_key = ?", (key,))
                row = dict(zip([c[0] for c in cur.description], cur.fetchone()))
                trace.phase = key
                (_, kind, _, _), = history_replay.replay(SimpleNamespace(db=db), [row])
                if trace.opens[key]:  # a runtime was started, so the Python side read these too
                    for name in [f"Src/{b}.luae" for b in host.BUNDLES] + [packtrace.SCHEMA]:
                        trace.add(name, True)
                rows.append({"key": key, "kind": kind, "paths": trace.paths(key)})
    finally:
        db.close()
    return {"rows": rows, "problems": trace.problems(entries)}


def replay_on(folder, store, keys):
    """Replay the stored battles `keys` in a child on the pack of `folder`, one runtime each. Returns {"rows": [{"key",
    "kind" (a verdict of history_replay), "paths": {path: found}}], "problems": Trace.problems over all of them}."""
    with tempfile.TemporaryDirectory() as tmp:
        ask, answer = Path(tmp) / "ask.json", Path(tmp) / "answer.json"
        ask.write_text(json.dumps({"store": str(store), "keys": keys}), encoding="utf-8")
        subprocess.run([sys.executable, "-m", "tools.packdiff", "here", str(ask), str(answer)], check=True,
                       cwd=REPO_ROOT, env={**os.environ, "GAMELAB_WORK_DIR": str(folder)})
        return json.loads(answer.read_text(encoding="utf-8"))


def cmd_here(args):
    ask = json.loads(Path(args.ask).read_text(encoding="utf-8"))
    Path(args.answer).write_text(json.dumps(replay_here(ask["store"], ask["keys"])), encoding="utf-8")
    return 0


def _played(args, folders, tid=None):
    """The part `audit` and `control` share: pick, say what is short, replay on b, say what went wrong. Returns
    (result of replay_on, True when every battle was replayed and nothing forbidden was read), or (None, False) when
    there is nothing to play."""
    store = store_path(args)
    db = open_store(store)
    try:
        picked = sample(db, packs.manifest_hash(folders[0]), history.engine_digest(), args.sample, tid)
    finally:
        db.close()
    what = "of pack a and this engine" + (f" fields hero {tid}" if tid is not None else "")
    if not picked:
        print(f"nothing played: no stored battle {what}")
        return None, False
    if len(picked) < args.sample:
        print(f"{args.sample} battles asked, {len(picked)} stored {what.replace('fields', 'that field')}")
    if not (folders[1] / "keys").is_dir():
        print("pack b has no keys folder: no battle here needs it, but tools.replay_battles will call it missing")
    got = replay_on(folders[1], store, [k for k, _ in picked])
    kinds = collections.Counter(r["kind"] for r in got["rows"])
    print(f"battles of {len({t for _, t in picked})} teams, each in a runtime of its own: "
          + ", ".join(f"{k} {v}" for k, v in sorted(kinds.items())))
    lost = sum(kinds[k] for k in ("hash differs", "not rebuilt", "not logged"))
    if lost:
        print(f"not replayed as stored: {lost}")
    classes = collections.Counter(packscope.left_out(n) for n in got["problems"]["left_out"])
    if classes:
        print("classes opened: " + ", ".join(f"{c} {k}" for c, k in sorted(classes.items())))
    print(packtrace.problems_line(got["problems"]))
    return got, not lost and not any(got["problems"].values())


def cmd_audit(args):
    folders = [packtrace.pack_folder(p) for p in (args.a, args.b)]
    keys = [packscope.battle_key(entries_of(f)) for f in folders]
    if packs.manifest_hash(folders[0]) == packs.manifest_hash(folders[1]):
        print("nothing played: a and b are the same pack, so a replay would say nothing about the key")
        return 1
    if keys[0] != keys[1]:
        print("nothing played: the battle keys differ, so no battle is carried")
        return 1
    print("same battle key: yes")
    if folders[1].parent.name == "packs" and folders[1].name not in packs.names():
        print("pack b is in a packs folder, which the gate compares with the PC: "
              "move a test pack to WORK/packscope/")
    got, clean = _played(args, folders)
    if got is None:
        return 1
    n, equal = len(got["rows"]), sum(1 for r in got["rows"] if r["kind"] == "same")
    print(f"carried battles replayed on the other pack: {equal} of {n} equal; "
          f"left-out classes opened: {len(got['problems']['left_out'])}")
    return 0 if clean and equal == n else 1


def cmd_control(args):
    folders = [packtrace.pack_folder(p) for p in (args.a, args.b)]
    a, b = (entries_of(f) for f in folders)
    if packscope.battle_key(a) == packscope.battle_key(b):
        print("nothing played: the battle keys are equal, so no differing entry can be read")
        return 1
    differ = {n for n, kind in compare_pkg.compare(dict(a), dict(b)).items()
              if kind != "same" and not packscope.left_out(n)}
    got, clean = _played(args, folders, args.tid)
    if got is None:
        return 1
    n, read = len(got["rows"]), sum(1 for r in got["rows"] if differ & r["paths"].keys())
    print(f"outcomes equal to the store: {sum(1 for r in got['rows'] if r['kind'] == 'same')} of {n}")
    print(f"keys differ; a differing entry was read in {read} of {n} battles that field the unit")
    return 0 if clean and read == n else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.packdiff", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    pack_help = f"one of {', '.join(packs.names())}, or a pack's work folder"
    dir_help = "history folder (default: GAMELAB_HISTORY_DIR, else <work>/history)"
    p = sub.add_parser("key", help="the battle key of one pack")
    p.add_argument("--pack", required=True, help=pack_help)
    p.add_argument("--verify", action="store_true", help="compare the files on disk with the manifest")
    p.add_argument("--register", action="store_true", help="verify, then write the key into the history folder's table")
    p.add_argument("--dir", help=dir_help)
    p.set_defaults(run=cmd_key)
    p = sub.add_parser("report", help="how two packs differ, and whether their battle keys are the same")
    p.add_argument("--a", required=True, help=pack_help)
    p.add_argument("--b", required=True, help=pack_help)
    p.add_argument("--names", choices=("left-out-changed",), help="print these entry names instead of the report")
    p.set_defaults(run=cmd_report)
    p = sub.add_parser("carry", help="stored battles of one pack and its equals")
    p.add_argument("--pack", help=f"{pack_help} (default: GAMELAB_WORK_DIR, else {packs.DEFAULT})")
    p.add_argument("--dir", help=dir_help)
    p.set_defaults(run=cmd_carry)
    for name, run, text in (("audit", cmd_audit, "replay stored battles of a on b, which has the same key"),
                            ("control", cmd_control, "replay battles of a with one hero on b, which has another key")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--a", required=True, help=pack_help)
        p.add_argument("--b", required=True, help=pack_help)
        if run is cmd_control:
            p.add_argument("--tid", type=int, required=True, help="the hero every battle must field")
        p.add_argument("--sample", type=history_replay._positive, required=True, metavar="N", help="battles to replay")
        p.add_argument("--dir", help=dir_help)
        p.set_defaults(run=run)
    p = sub.add_parser("here", help="the child of audit and control: the pack of GAMELAB_WORK_DIR")
    p.add_argument("ask")
    p.add_argument("answer")
    p.set_defaults(run=cmd_here)
    args = ap.parse_args(argv)
    try:
        return args.run(args)
    except NoPack as e:
        print(e, file=sys.stderr)
        return 3
    except NoStore as e:
        print(e, file=sys.stderr)
        return 2
    except packscope.PackKeyError as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
