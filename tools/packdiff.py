"""Do two script packs give the battle engine the same files, and which stored battles does that carry (SIM-20).

    .venv/bin/python -m tools.packdiff key --pack hotupdate [--verify] [--register]
    .venv/bin/python -m tools.packdiff report --a hotupdate --b v125010
    .venv/bin/python -m tools.packdiff carry [--pack hotupdate]
    .venv/bin/python -m tools.packdiff audit --a hotupdate --b WORK/packscope/NAME --sample 20
    .venv/bin/python -m tools.packdiff control --a hotupdate --b v125010 --tid T --sample 5
    .venv/bin/python -m tools.packdiff sample --pack hotupdate --out FILE [--per 20] [--again]
    .venv/bin/python -m tools.packdiff compare --sample FILE --a PACK --b PACK --out DIR [--workers N] [--heroes T1,T2]
        [--same] [--hotfix-a auto] [--hotfix-b auto]
        [--control T --control-group G]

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

- `sample` and `compare` (SIM-22) measure what a pack with another key changes. `sample` plays nothing: it writes stored
  battles of a pack into one file that holds all their inputs, so `compare` needs no store and can run on the PC. For
  every (line, hero) it takes the first `--per` wins and `--per` losses by battle key; line and stage are those of the
  battle's first sighting. A battle whose blobs are not all stored is `no input` and left out. A blob stands in the
  first battle of the file that names it.
- `compare` plays every battle of the sample on a and on b, in children with GAMELAB_WORK_DIR on the pack, through
  `history_replay.replay` (scratch spool, nothing logged to a store), and writes `report.json` into `--out`. A battle has
  one outcome, the first that fits: `error` (on a side), `win to loss`, `loss to win`, `other result` (two results that
  are both no win), `damage differs`, `time only`, `equal`. The largest relative damage difference is over every battle
  without an error, relative to the larger of the two. `input differs` counts battles whose input hash is not the stored
  one: the pack's own tables are a part of the input. A battle without an answer from both sides (the run was
  interrupted, or a child died) is in no table. The tables by line and by hero (most errors first, then flips, then the
  difference) are printed too, because a PC run brings back its log only. Pack a against the store is counted
  apart for battles that today's engine digest stored and for older ones: there the engine may be what changed.
  Which pack was played is shown, not assumed: every child answers with the hash of the pack its engine reads, and the
  files of both packs are compared with their manifests before and after (as `key --verify`). A child on another pack,
  files that changed, a battle without both answers: the run is unfinished, `finished: false` in the report, with one
  line for each reason. Two packs with one hash are refused, except with `--same`, the control run: it plays one
  pack twice, and every battle should be equal.
  `--hotfix-a auto` and `--hotfix-b auto` play that side with the pack's startup hotfix file (`gamelab.hotfix`; refused
  when it has none), under the hash of pack and file; the default `off` plays the pack alone. So the same pack as a and
  b, with the file on one side, measures what the file changes. `--control T` is a check of that measurement: a fight of
  a team with hero T, which the difference is about, and of the team without, 3 seeds each, on both sides, against the
  monsters of the single-field battle group of `--control-group`. Take one where the fight lasts half a minute: a fight
  of a few seconds ends before a difference shows. It holds when
  every fight with T differs and every other one is equal in every number; when it does not, the exit code is 1.

`report --names` prints entry names and `compare` hero numbers; everything else prints counts
(docs/data-policy.md).

Exit codes: 0 done (`report`, `compare`: also when the packs differ), 1 no key for a pack, a failed `--verify`, a table that
cannot be used, an `audit` or `control` that does not hold or has nothing to play, no battle to sample, a sample that is
damaged or of another pack, or a `compare` that is refused or unfinished, 2 a usage error, an output that is refused or no history store,
3 no readable manifest (`compare`: no decoded pack) in the folder, 4 a finished `compare` with battles that fail on pack b
and not on pack a: the tables and the report are whole, but those battles say nothing about the winner, 5 a finished
`compare` with battles that fail on both packs and none that fails on b alone: those failures are no difference between the
packs, but the battles were not compared. Battles that fail on pack a alone leave the code at 0; the last line counts them.
"""
import argparse
import bisect
import collections
import concurrent.futures
import contextlib
import hashlib
import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

from gamelab import hotfix, packs, packscope
from gamelab.paths import REPO_ROOT, WORK_DIR_ENV, InsideRepoError, ensure_outside_repo, work_dir
from gamelab.sim import host
from tools import compare_pkg, history, history_replay, lineup, packtrace, replay_battles, run_cost

# The team of `compare --control`: level and quality of the heroes, the hero's mates, and who takes its place.
CONTROL_LEVEL, CONTROL_QUALITY = 210, 8
CONTROL_MATES, CONTROL_OTHER, CONTROL_SEEDS = (5, 12, 31, 44), 7, (1, 2, 3)

AREAS = ("bundles and schema", "start-up files", "battle scripts", "config", "other")


class Side(NamedTuple):
    """One side of `compare`: a pack folder, its hotfix mode and the hash of what it plays."""
    folder: Path
    mode: str
    pack: str


class NoPack(Exception):
    pass


class NoStore(Exception):
    pass


class Refused(Exception):
    """An output that is not written."""


class BadSample(Exception):
    pass


class NotPlayed(Exception):
    """`compare` stopped before it played a battle."""


def entries_of(folder):
    """[(name, sha256 or None)] of the pack in work folder `folder`, as its manifest lists them. Raises NoPack."""
    path = folder / "igame" / "manifest.json"
    try:
        return [(e["name"], e.get("sha256")) for e in json.loads(path.read_text(encoding="utf-8"))["entries"]]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise NoPack(f"no readable manifest at {path} ({type(e).__name__})") from e


def verify(folder, entries, left_out=packscope.left_out):
    """Counter of the pack's files that are in the key: "equal", "differ" and "missing" against `entries`, and
    "unlisted" for a file with no entry (dotfiles apart: no path the engine builds names one) and for every link below
    `igame/`, whatever its name: what it leads to can change. `left_out(name)`: which files are not compared (default:
    those outside the key)."""
    root, out = folder / "igame", collections.Counter()
    want = {n: sha for n, sha in entries if not left_out(n)}
    for name, sha in want.items():
        try:
            data = (root / name).read_bytes()
        except OSError:
            out["missing"] += 1
            continue
        out["equal" if hashlib.sha256(data).hexdigest() == sha else "differ"] += 1
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        if path.is_symlink() or (name not in want and name != "manifest.json" and not left_out(name)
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
                       cwd=REPO_ROOT, env={**os.environ, WORK_DIR_ENV: str(folder), hotfix.ENV: "off"})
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


# What a battle of the sample file carries: what `history_replay` and `history.rebuild` read, and the engine.
SAMPLED = tuple(history_replay._COLS.split(", ")) + (
    "engine_digest", "grp", "rule", "seed", "artifact_id", "artifact_level", "artifact_swap", "units", "hero_blobs")
READ_ROWS = 200_000  # rows of one read: a reader blocks the store's writers, which wait 60 s
CHUNK = 50  # battles of one child: they share the template, so the child loads the pack once
OUTCOMES = ("equal", "win to loss", "loss to win", "other result", "damage differs", "time only", "error")
INTERRUPTED = "the run was interrupted"


def _table(db, what, table, where="1", params=()):
    """The rows of `table` in rowid order, read in parts so that no read lock is held for long."""
    last = -1
    while True:
        rows = db.execute(f"SELECT rowid, {what} FROM {table} WHERE rowid > ? AND {where} ORDER BY rowid LIMIT ?",
                          (last, *params, READ_ROWS)).fetchall()
        yield from (r[1:] for r in rows)
        if len(rows) < READ_ROWS:
            return
        last = rows[-1][0]


def _heroes(units):
    return sorted({u[1] for u in json.loads(units) if u[0] == "hero"})


def _blob_names(row):
    return [row["data_blob"], row["team_blob"], *json.loads(row["hero_blobs"])]


def _line_order(line):
    return line is None, str(line)


def pick(db, pack_hash, per):
    """(battle keys sorted, {key: (line, stage)}, battles with a result, how many of them have no input)."""
    seen, places = {}, {}
    for key, line, stage in _table(db, "battle_key, line, stage", "sightings"):
        if key not in seen:
            seen[key] = places.setdefault((line, stage), (line, stage))
    stored = {sha for sha, in db.execute("SELECT sha256 FROM blobs")}
    strata, total, no_input = collections.defaultdict(list), 0, 0
    for key, result, units, data, team, heroes in _table(
            db, "battle_key, result, units, data_blob, team_blob, hero_blobs", "battles",
            "pack_hash = ? AND result IS NOT NULL", (pack_hash,)):
        total += 1
        if not units or not heroes or not stored.issuperset([data, team, *json.loads(heroes)]):
            no_input += 1
            continue
        line = seen.get(key, (None, None))[0]
        for tid in _heroes(units):
            first = strata[line, tid, result == 1]
            if len(first) < per or key < first[-1]:
                bisect.insort(first, key)
                del first[per:]
    keys = sorted({k for first in strata.values() for k in first})
    return keys, {k: seen.get(k, (None, None)) for k in keys}, total, no_input


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.part-{os.getpid()}")
    part.write_bytes(data)
    os.replace(part, path)


def cmd_sample(args):
    out = ensure_outside_repo(args.out)
    folder = packtrace.pack_folder(args.pack)
    pack = packs.manifest_hash(folder)
    if not pack:
        raise NoPack(f"no manifest in {folder / 'igame'}")
    db = open_store(store_path(args))
    try:
        keys, places, total, no_input = pick(db, pack, args.per)
        if no_input:
            print(f"no input: {no_input} battles whose blobs are not all stored are left out")
        if not keys:
            print(f"nothing sampled: {total} battles of pack {pack} with a result")
            return 1
        rows, written = [], set()
        for key in keys:
            values = db.execute(f"SELECT {', '.join(SAMPLED)} FROM battles WHERE battle_key = ?", (key,)).fetchone()
            row = dict(zip(SAMPLED, values))
            row["line"], row["stage"] = places[key]
            new = sorted(set(_blob_names(row)) - written)
            written.update(new)
            row["blobs"] = {sha: bytes(db.execute("SELECT data FROM blobs WHERE sha256 = ?", (sha,)).fetchone()[0]).hex()
                            for sha in new}
            rows.append(row)
    finally:
        db.close()
    wins = sum(1 for r in rows if r["result"] == 1)
    head = {"pack": pack, "per": args.per, "battles": len(rows), "of": total, "no_input": no_input,
            "lines": len({r["line"] for r in rows}), "heroes": len({t for r in rows for t in _heroes(r["units"])}),
            "wins": wins, "losses": len(rows) - wins}
    data = "".join(history.canon(x) + "\n" for x in [head, *rows]).encode("utf-8")
    if out.exists() and out.read_bytes() != data:
        if not args.again:
            raise Refused(f"{out} holds another sample: --again replaces it")
        _write(out, data)
    elif not out.exists():
        _write(out, data)
    print(f"sample: {len(rows)} battles of {total} with a result, {head['lines']} lines, {head['heroes']} heroes, "
          f"{wins} wins and {len(rows) - wins} losses; {len(data) / 1e6:.1f} MB")
    return 0


def read_sample(path):
    """(header, battles, {sha256: hex}) of a sample file. Raises BadSample."""
    try:
        head, *rows = [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines()]
        blobs = {sha: data for r in rows for sha, data in r.pop("blobs").items()}
        whole = (len(rows) == head["battles"] and all(set(SAMPLED) <= r.keys() for r in rows)
                 and blobs.keys() >= {sha for r in rows for sha in _blob_names(r)} and head["pack"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        raise BadSample(f"no readable sample at {path} ({type(e).__name__})") from e
    if not whole:
        raise BadSample(f"the sample at {path} is not whole")
    return head, rows, blobs


def play_here(rows, blobs):
    """The child of `compare`: {"pack": the hash of the pack that this process's engine reads, "battles": {battle key:
    outcome}} of the battles `rows` on the pack of GAMELAB_WORK_DIR. The store that `history_replay` reads is made of the
    sample, in memory."""
    db = sqlite3.connect(":memory:")
    try:
        db.execute(f"CREATE TABLE battles ({', '.join(SAMPLED)})")
        db.execute("CREATE UNIQUE INDEX battle ON battles (battle_key)")
        db.execute("CREATE TABLE sightings (battle_key, stage)")
        db.execute("CREATE TABLE blobs (sha256 PRIMARY KEY, data)")
        db.executemany(f"INSERT INTO battles VALUES ({', '.join('?' * len(SAMPLED))})",
                       [[r[c] for c in SAMPLED] for r in rows])
        db.executemany("INSERT INTO sightings VALUES (?, ?)", [(r["battle_key"], r["stage"]) for r in rows])
        db.executemany("INSERT INTO blobs VALUES (?, ?)", [(sha, bytes.fromhex(x)) for sha, x in blobs.items()])
        out = {}
        for row, verdict, detail, line in history_replay.replay(SimpleNamespace(db=db), rows):
            got = {k: line[k] for k in ("result", "damage", "battle_secs", "error")} if line else {
                "result": None, "damage": None, "battle_secs": None, "error": detail or verdict}
            out[row["battle_key"]] = {**got, "verdict": verdict}
        return {"pack": lineup.pack_hash(), "battles": out}  # after the play, so it is the pack the runtime was loaded from
    finally:
        db.close()


def control_here(tid, group):
    """The child of `compare --control`: {"pack", "fights": [[output for each seed] of the team with hero `tid`, the same
    without]}; an output is None when the fight raised."""
    lua, fights = None, []
    for first in (tid, CONTROL_OTHER):
        fights.append([])
        heroes = [{"tid": t, "level": CONTROL_LEVEL, "quality": CONTROL_QUALITY} for t in (first, *CONTROL_MATES)]
        for seed in CONTROL_SEEDS:
            try:
                if lua is None:
                    lua = host.new_runtime()
                    host.load(lua)
                out = host.run(lua, host.stage(lua, group, heroes, seed=seed), ults="auto")
            except Exception as e:  # the engine is left mid-battle: the next fight gets a new runtime
                print(f"a control fight raised {type(e).__name__}", file=sys.stderr)
                lua = out = None
            fights[-1].append(out)
    return {"pack": lineup.pack_hash(), "fights": fights}


def cmd_play(args):
    ask = json.loads(Path(args.ask).read_text(encoding="utf-8"))
    got = control_here(*ask["control"]) if "control" in ask else play_here(ask["rows"], ask["blobs"])
    Path(args.answer).write_text(json.dumps(got), encoding="utf-8")
    return 0


class Children:
    """The running children of `compare`, so that an interrupted run ends them and starts no other."""

    def __init__(self):
        self.lock, self.running, self.stopped = threading.Lock(), set(), False

    def run(self, cmd, env):
        """The exit code, or None when the run was stopped before the child started."""
        with self.lock:
            if self.stopped:
                return None
            child = subprocess.Popen(cmd, cwd=REPO_ROOT, env=env, stdout=subprocess.DEVNULL)
            self.running.add(child)
        try:
            return child.wait()
        finally:
            with self.lock:
                self.running.discard(child)

    def stop(self):
        with self.lock:
            self.stopped = True
            for child in self.running:
                child.kill()


def ask_child(side, question, children, what):
    """The answer of a `play` child on `side` to `question`; None when it gave none. `what` is what is lost then."""
    env = {**os.environ, WORK_DIR_ENV: str(side.folder), hotfix.ENV: side.mode}
    env.pop(history.HISTORY_ENV, None)
    with tempfile.TemporaryDirectory() as tmp:
        ask, answer = Path(tmp) / "ask.json", Path(tmp) / "answer.json"
        ask.write_text(json.dumps(question), encoding="utf-8")
        code = children.run([sys.executable, "-m", "tools.packdiff", "play", str(ask), str(answer)], env)
        if code == 0:
            return json.loads(answer.read_text(encoding="utf-8"))
        if code is not None and not children.stopped:
            print(f"a child ended with code {code}: {what} have no answer", file=sys.stderr)
        return None


def play_on(side, rows, blobs, children):
    """`play_here` in a child on `side`; None when the child gave no answer."""
    return ask_child(side, {"rows": rows, "blobs": blobs}, children, f"{len(rows)} battles")


def control(sides, tid, group):
    """({"with": [verdict for each seed], "without": ...}, whether the control holds) of the fights of `control_here` on
    both sides. A verdict is "equal" or "differs" in any number, or "error" without an answer from both."""
    children = Children()
    try:
        answers = [ask_child(s, {"control": [tid, group]}, children, "the control fights") for s in sides]
    finally:
        children.stop()
    none = [[None] * len(CONTROL_SEEDS)] * 2
    a, b = (x["fights"] if x and x["pack"] == s.pack else none for x, s in zip(answers, sides))
    got = {name: ["error" if x is None or y is None else "differs" if replay_battles.deep_diffs(x, y)[1] else "equal"
                  for x, y in zip(*fights)] for name, *fights in zip(("with", "without"), a, b)}
    return got, set(got["with"]) == {"differs"} and set(got["without"]) == {"equal"}


@contextlib.contextmanager
def _signals():
    """SIGTERM and SIGHUP interrupt the block as SIGINT does; after the first, all are ignored until its end."""
    names = [getattr(signal, n) for n in ("SIGINT", "SIGTERM", "SIGHUP") if hasattr(signal, n)]

    def stop(*_):
        for s in names:
            signal.signal(s, signal.SIG_IGN)
        raise KeyboardInterrupt
    old = {s: signal.signal(s, stop) for s in names}
    try:
        yield
    finally:
        for s, handler in old.items():
            signal.signal(s, handler)


def play_both(sides, rows, blobs, workers):
    """({key: outcome} on a, the same on b, [why the run is not finished]). What a child played on another pack than its
    side's is left out."""
    same = collections.defaultdict(list)
    for r in sorted(rows, key=lambda r: r["battle_key"]):
        same[r["data_blob"], r["team_blob"], r["ults"]].append(r)
    chunks = [group[i:i + CHUNK] for _, group in sorted(same.items()) for i in range(0, len(group), CHUNK)]
    children, outcomes, faults, wrong = Children(), ({}, {}), [], collections.Counter()
    pool = concurrent.futures.ThreadPoolExecutor(workers)
    try:
        jobs = {}
        for chunk in chunks:
            need = {sha: blobs[sha] for r in chunk for sha in _blob_names(r)}
            for side, out in zip(sides, outcomes):
                jobs[pool.submit(play_on, side, chunk, need, children)] = out, side.pack
        for job in concurrent.futures.as_completed(jobs):
            (out, pack), answer = jobs[job], job.result()
            if answer and answer["pack"] == pack:
                out.update(answer["battles"])
            elif answer:
                wrong[pack, answer["pack"] or "(none)"] += 1
    except KeyboardInterrupt:
        faults.append(INTERRUPTED)
    finally:
        children.stop()
        pool.shutdown(cancel_futures=True)
    faults += [f"{n} children for pack {pack} played on pack {got}" for (pack, got), n in sorted(wrong.items())]
    return *outcomes, faults


def pack_faults(sides):
    """[what is wrong with the files of the packs], [] when they are what the manifests of `sides` say."""
    faults = []
    for folder, mode, pack in dict.fromkeys(sides):
        try:
            got = verify(folder, entries_of(folder))
            now = hotfix.pack_hash(folder, mode)
        except (NoPack, hotfix.HotfixError) as e:
            faults.append(str(e))
            continue
        if now != pack:
            faults.append(f"the manifest of pack {pack} is another one now")
        if got["differ"] or got["missing"] or got["unlisted"]:
            faults.append(f"the files of pack {pack} are not those of its manifest: differ {got['differ']}, "
                          f"missing {got['missing']}, not in the manifest {got['unlisted']}")
    return faults


def outcome(a, b):
    """The one of OUTCOMES of a battle that came out as `a` and as `b`."""
    if a["result"] is None or b["result"] is None:
        return "error"
    if (a["result"] == 1) != (b["result"] == 1):
        return "win to loss" if a["result"] == 1 else "loss to win"
    if a["result"] != b["result"]:
        return "other result"
    if a["damage"] != b["damage"]:
        return "damage differs"
    return "equal" if a["battle_secs"] == b["battle_secs"] else "time only"


def _damage_difference(a, b):
    if a["result"] is None or b["result"] is None or a["damage"] == b["damage"]:
        return 0.0
    return abs(a["damage"] - b["damage"]) / max(abs(a["damage"]), abs(b["damage"]))


def tally(battles):
    """The counts of one table row over `battles` of the report."""
    n = collections.Counter(x["outcome"] for x in battles)
    return {"played": len(battles), **{k: n[k] for k in OUTCOMES if k != "error"},
            "largest damage difference": max((x["damage_difference"] for x in battles), default=0.0),
            **{f"errors {s}": sum(1 for x in battles if x[s]["result"] is None) for s in "ab"},
            "errors both": sum(1 for x in battles if x["a"]["result"] is None and x["b"]["result"] is None),
            "errors b only": sum(1 for x in battles if x["b"]["result"] is None and x["a"]["result"] is not None),
            **{f"input differs {s}": sum(1 for x in battles if x[s]["verdict"] == "hash differs") for s in "ab"},
            "a equals the store": sum(1 for x in battles if x["a"]["verdict"] == "same")}


def _flips(row):
    return row["win to loss"] + row["loss to win"]


def _errors(row):
    return f"errors old {row['errors a']} new {row['errors b']} both {row['errors both']}"


def _short(row):
    return (f"played {row['played']}, {_errors(row)}, equal {row['equal']}, win to loss "
            f"{row['win to loss']}, loss to win {row['loss to win']}, other result {row['other result']}, damage differs "
            f"{row['damage differs']}, time only {row['time only']}, largest {row['largest damage difference']:.1%}")


def make_report(head, sides, rows, a, b, faults):
    battles = []
    for r in sorted(rows, key=lambda r: r["battle_key"]):
        key = r["battle_key"]
        if key in a and key in b:
            battles.append({"key": key, "engine": r["engine_digest"], "line": r["line"], "stage": r["stage"],
                            "heroes": _heroes(r["units"]), "store": {k: r[k] for k in ("result", "damage", "battle_secs")},
                            "a": a[key], "b": b[key], "outcome": outcome(a[key], b[key]),
                            "damage_difference": _damage_difference(a[key], b[key])})
    lines, heroes = collections.defaultdict(list), collections.defaultdict(list)
    for x in battles:
        lines[x["line"]].append(x)
        for tid in x["heroes"]:
            heroes[tid].append(x)
    engine, store = history.engine_digest(), {}
    for name, ours in (("today's engine", True), ("older engines", False)):
        part = [x for x in battles if (x["engine"] == engine) == ours]
        store[name] = {"played": len(part), "equal": sum(1 for x in part if x["a"]["verdict"] == "same")}
    if len(battles) < len(rows):
        faults = [*faults, f"{len(battles)} of {len(rows)} battles have both answers"]
    return {"finished": not faults, "unfinished_because": faults, "pack_a": sides[0].pack, "pack_b": sides[1].pack,
            "hotfix_a": sides[0].mode, "hotfix_b": sides[1].mode,
            "engine": engine, "a_against_the_store": store, "sample": head, "asked": len(rows), "total": tally(battles),
            "lines": [{"line": k, **tally(lines[k])} for k in sorted(lines, key=_line_order)],
            "heroes": [{"hero": k, **tally(heroes[k])} for k in sorted(heroes)], "battles": battles}


def cmd_compare(args):
    out = ensure_outside_repo(args.out) / "report.json"
    folders = [packtrace.pack_folder(p) for p in (args.a, args.b)]
    for folder in folders:
        if not packtrace.decoded(folder):
            raise NoPack(f"no decoded pack in {folder / 'igame'}")
    sides = []
    for name, folder, mode in zip("ab", folders, (args.hotfix_a, args.hotfix_b)):
        if mode == "auto" and hotfix.selected(folder, mode) is None:
            raise NotPlayed(f"nothing played: pack {name} has no hotfix file")
        sides.append(Side(folder, mode, hotfix.pack_hash(folder, mode)))
    hashes = [s.pack for s in sides]
    if (args.control is None) != (args.control_group is None):
        raise NotPlayed("nothing played: --control and --control-group go together")
    if args.control is not None and (args.same or hashes[0] == hashes[1]):
        raise NotPlayed("nothing played: --control needs two sides that differ")
    head, rows, blobs = read_sample(args.sample)
    sampled = packs.manifest_hash(folders[0])  # what `sample` took: battles of the pack alone
    if head["pack"] != sampled:
        raise BadSample(f"nothing played: the sample is of pack {head['pack']}, pack a is {sampled}")
    if (hashes[0] == hashes[1]) != args.same:
        raise NotPlayed(f"nothing played: --same is for one pack twice, a is {hashes[0]} and b is {hashes[1]}" if args.same
                        else f"nothing played: a and b are the same pack, {hashes[0]} (--same plays it twice, as a control)")
    faults = pack_faults(sides)
    if faults:
        raise NotPlayed("\n".join(f"unfinished, nothing played: {x}" for x in faults))
    with _signals():  # also while it prints: the log is all that a PC run brings back
        a, b, faults = play_both(sides, rows, blobs, args.workers or run_cost.workers_why()[0])
        checked = None
        if INTERRUPTED not in faults:  # then it is unfinished anyway, and the PC gives it seconds to end
            try:
                checked = control(sides, args.control, args.control_group) if args.control is not None else None
                faults += pack_faults(sides)
            except KeyboardInterrupt:
                faults.append(INTERRUPTED)
        report = make_report(head, sides, rows, a, b, faults)
        if checked:
            report["control"] = {"hero": args.control, "holds": checked[1], **checked[0]}
        _write(out, (json.dumps(report, indent=1, sort_keys=True) + "\n").encode("utf-8"))
        say_report(args, report)
        sys.stdout.flush()
    if not report["finished"] or (checked and not checked[1]):
        return 1
    total = report["total"]
    return 4 if total["errors b only"] else 5 if total["errors both"] else 0


def say_report(args, report):
    of = {h["hero"]: h for h in report["heroes"]}
    for tid in args.heroes:
        h = of.get(tid) or tally([])
        print(f"hero {tid}: played {h['played']}, {_errors(h)}, equal {h['equal']}, flips {_flips(h)} (win to loss "
              f"{h['win to loss']}, loss to win {h['loss to win']}), damage differs {h['damage differs']}")
    print("by line:")
    for x in report["lines"]:
        print(f"  {'no line' if x['line'] is None else x['line']}: {_short(x)}")
    print("by hero, most errors first, then flips, then difference:")
    for x in sorted(report["heroes"], key=lambda x: (-x["errors a"] - x["errors b"], -_flips(x), -x["largest damage difference"], x["hero"])):
        print(f"  {x['hero']}: {_short(x)}")
    t = report["total"]
    print(f"input differs: old {t['input differs a']}, new {t['input differs b']}; "
          f"largest damage difference {t['largest damage difference']:.1%}")
    for why in report["unfinished_because"]:
        print(f"unfinished: {why}")
    if "control" in report:
        c = report["control"]
        print(f"control, hero {c['hero']}: {c['with'].count('differs')} of {len(c['with'])} fights with it differ, "
              f"{c['without'].count('equal')} of {len(c['without'])} without it are equal; errors "
              f"{(c['with'] + c['without']).count('error')}: " + ("holds" if c["holds"] else "does NOT hold"))
    if t["errors b only"]:
        print(f"warning: {t['errors b only']} battles fail on the new pack and not on the old one: "
              "they are no evidence that nothing changed")
    lost = t["errors a"] + t["errors b only"]
    print(f"compare: {t['played']} battles; old pack against the store: {t['a equals the store']} of {t['played']} equal ("
          + ", ".join(f"{k} {v['equal']} of {v['played']}" for k, v in report["a_against_the_store"].items()) + "); "
          f"new against old: {t['equal']} equal, {_flips(t)} winner flips, {t['other result']} other result, "
          f"{t['damage differs']} damage differs, {t['time only']} time only; errors: old {t['errors a']}, new "
          f"{t['errors b']}; "
          + (f"{lost} battles could not be compared (both packs {t['errors both']}, old only "
             f"{t['errors a'] - t['errors both']}, new only {t['errors b only']}); " if lost else "")
          + f"old pack {report['pack_a']}, new pack {report['pack_b']}"
          + "".join(f"; {name} pack with its hotfix file" for name, k in (("old", "hotfix_a"), ("new", "hotfix_b"))
                    if report[k] == "auto")
          + (": the same pack twice, a control run" if args.same else ""))


def _control(text):
    tid = int(text)
    if tid in (*CONTROL_MATES, CONTROL_OTHER):
        raise argparse.ArgumentTypeError(f"hero {tid} is in the team of the control fight anyway")
    return tid


def _hero_list(text):
    return [int(x) for x in text.split(",")]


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
    p = sub.add_parser("sample", help="write stored battles of a pack, with their inputs, for compare")
    p.add_argument("--pack", required=True, help=pack_help)
    p.add_argument("--out", required=True, metavar="FILE", help="the sample file, in the work folder")
    p.add_argument("--per", type=history_replay._positive, default=20, metavar="N",
                   help="wins, and losses, of each hero on each line (default 20)")
    p.add_argument("--again", action="store_true", help="replace a file that holds another sample")
    p.add_argument("--dir", help=dir_help)
    p.set_defaults(run=cmd_sample)
    p = sub.add_parser("compare", help="play the battles of a sample on two packs")
    p.add_argument("--sample", required=True, metavar="FILE", help="what `sample` wrote, of pack a")
    p.add_argument("--a", required=True, help=pack_help)
    p.add_argument("--b", required=True, help=pack_help)
    p.add_argument("--out", required=True, metavar="DIR", help="the folder of report.json, in the work folder")
    p.add_argument("--workers", type=history_replay._positive, metavar="N",
                   help="children at a time (default: tools.run_cost's)")
    p.add_argument("--heroes", type=_hero_list, default=[], metavar="T1,T2", help="also print one line for each hero")
    p.add_argument("--same", action="store_true", help="a control run: a and b are the same pack")
    for side in "ab":
        p.add_argument(f"--hotfix-{side}", choices=hotfix.MODES, default="off",
                       help=f"play pack {side} with its startup hotfix file (auto) or alone (default)")
    p.add_argument("--control", type=_control, metavar="T",
                   help="also play 3 fights with hero T and 3 without on both sides: only those with T must differ")
    p.add_argument("--control-group", type=int, metavar="G", help="the battle group of those fights")
    p.set_defaults(run=cmd_compare)
    p = sub.add_parser("play", help="the child of compare: the pack of GAMELAB_WORK_DIR")
    p.add_argument("ask")
    p.add_argument("answer")
    p.set_defaults(run=cmd_play)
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
    except (NoStore, Refused, InsideRepoError, run_cost.WorkersError) as e:
        print(e, file=sys.stderr)
        return 2
    except (packscope.PackKeyError, BadSample, NotPlayed, hotfix.HotfixError) as e:
        print(e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
