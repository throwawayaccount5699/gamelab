"""OPT-41: re-check saved lineup winners on the current engine (select, replay, verdicts, report).

    .venv/bin/python -m tools.recheck [--plan] [--dir DIR] [--history DIR] [--min-wins N] [--stage S ...]
                                      [--limit N] [--json PATH] [--verbose]

`--plan` prints the four selection lines and plays nothing. Without it the matched battles of each selected result are
replayed with `history_replay.replay` (READ IN CODE tools/history_replay.py: `replay(store, rows)` uses `store.db` only,
through `history.rebuild`, and returns [(row, kind, detail, line)] in its own play order; a read-only
`SimpleNamespace(db=db)` is enough) and each team and result gets a verdict. Rows of another pack are not played.
`--limit N` replays only the first N selected results that have a team; `--json PATH` writes the verdicts (refused
for `--plan`, for a path inside the saved-results or history folder, and for a folder that does not exist);
`--verbose` prints one line per result.

Why: the winners saved in `WORK/lineup/*.json` were searched on older engines. This tool is report-only: it never
writes a result file, because the result key (tools/stage_pngs.py `result_key`) holds buff, account, captures and
options besides the code digest, and a file under the current key would tell stage_pngs the search ran. It finds which
saved teams can be replayed from the battle history store (the store is opened read-only, `mode=ro`) and replays
them on the current engine, unless `--plan`, which plays no battle and only counts what is selectable. A stored error
row that errors again with the same text is an unchanged outcome (replayed, `same`); another error is a failure.

A lineup run's argv holds `--json <path>` whose last
component is the saved file's name; a run may carry a
Windows path, so the path is split on `/` and `\\`. Files that predate the store
cannot be replayed.

Store schema (READ IN CODE tools/history.py `_SCHEMA`): `runs` (run_id, tool, argv as JSON, engine_digest, started_at,
finished_at), `battles` (battle_key, input_hash, seed, team_key = sorted hero ids joined by `-`, units as
[[kind, tid, square]] with kind hero|sub|pet, artifact_id, artifact_level, artifact_swap, result, damage, ...) and
`sightings` (battle_key, run_id, stage as text, ...): a team's battles are those sighted for the entry's own stage.

Exit 0 when every selected team was matched and (without `--plan`) re-checked, whatever the outcomes; 1 when a team
did not match or a matched team was not re-checked (a battle failed); 2 for a usage error, a missing store or folder,
a `--stage` with no saved entry, or a `--json` path that is refused. Output is counts only (no hero ids, no uid).
"""
import argparse
import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

from tools import history, lineup
from tools.history_replay import _COLS, replay
from tools.stage_pngs import winners

_SELECT = f"SELECT {_COLS}, seed, units, artifact_id, artifact_level FROM battles"


def saved_entries(folder):
    """(entries, files, unreadable): one entry per stage of each `*.json` of `folder`, in file-name then stage order,
    as dicts of file (name), stage (int when numeric), inputs and doc (the stage's document). A file that is not JSON
    or has no `stages` dict is counted as unreadable and gives no entry."""
    entries, files, unreadable = [], 0, 0
    for path in sorted(Path(folder).glob("*.json"), key=lambda p: p.name):
        files += 1
        try:
            with open(path, encoding="utf-8") as f:
                top = json.load(f)
            stages = top["stages"]
            if not isinstance(stages, dict):
                raise TypeError("stages")
        except (OSError, ValueError, KeyError, TypeError):
            unreadable += 1
            continue
        inputs = top.get("inputs") if isinstance(top.get("inputs"), dict) else {}
        for k in sorted(stages, key=lambda s: (0, int(s)) if str(s).isdigit() else (1, str(s))):
            entries.append({"file": path.name, "stage": int(k) if str(k).isdigit() else k, "inputs": inputs,
                            "doc": stages[k]})
    return entries, files, unreadable


def runs_by_file(db):
    """file name -> (run_id, engine_digest) of the newest finished lineup run whose argv holds `--json PATH` (the
    name is PATH's last component after splitting on `/` and `\\`; the last `--json` wins, as argparse does)."""
    out = {}
    cur = db.execute("SELECT run_id, engine_digest, argv FROM runs WHERE tool = 'lineup' AND finished_at IS NOT NULL "
                     "ORDER BY started_at, run_id")
    for run_id, digest, argv in cur:
        try:
            argv = json.loads(argv)
        except (TypeError, ValueError):
            continue
        if not isinstance(argv, list) or "--json" not in argv:
            continue
        i = len(argv) - 1 - argv[::-1].index("--json")
        if i + 1 < len(argv) and isinstance(argv[i + 1], str):
            out[re.split(r"[\\/]", argv[i + 1])[-1]] = (run_id, digest)
    return out


def _run_battles(db, run_id, where="", params=(), stage=None):
    sub, sp = "SELECT battle_key FROM sightings WHERE run_id = ?", (run_id,)
    if stage is not None:
        sub, sp = sub + " AND stage = ?", (run_id, str(stage))
    return db.execute(f"{_SELECT} WHERE battle_key IN ({sub}) {where}", (*sp, *params))


def template_artifact(db, run_id):
    """The single distinct (artifact_id, artifact_level) over the run's sighted battles with artifact_swap 0 or NULL
    (the template's own pair), or None when there is not exactly one."""
    pairs = db.execute("SELECT DISTINCT artifact_id, artifact_level FROM battles WHERE artifact_swap IS NOT 1 "
                       "AND battle_key IN (SELECT battle_key FROM sightings WHERE run_id = ?)", (run_id,)).fetchall()
    return tuple(pairs[0]) if len(pairs) == 1 else None


def team_rows(db, run_id, winner, seed_list, template, stage=None):
    """(verdict, rows): `matched` with one row (dict of the history_replay `_COLS`) per seed; else `missing` (a seed
    with no battle), `ambiguous` (a seed with several input hashes, or `artifact: null` with no single template pair)
    or `stored outcome differs` (wins or damage of the matched rows differ from the winner's), rows empty.
    Candidates: battles sighted in the run with team_key = the sorted hero ids joined by `-`; a seed's battle has the
    winner's hero order, the seed, the artifact pair (the winner's, else the template's) and, when the winner has
    `slots`, squares equal to the hero+sub squares or to the hero+sub+pet squares. With `stage`, only battles sighted for
    that stage (the sightings' `stage` column is text)."""
    order = list(winner["order"])
    key = "-".join(str(t) for t in sorted(order))
    if winner["artifact"] is None:
        pair = template
    else:
        pair = (winner["artifact"], winner["level"])
    cur = _run_battles(db, run_id, "AND team_key = ?", (key,), stage)
    names = [c[0] for c in cur.description]
    cands = [dict(zip(names, r)) for r in cur]
    chosen, missing, ambiguous = [], False, False
    for seed in seed_list:
        hashes = {}
        for c in sorted(cands, key=lambda c: c["battle_key"]):
            units = json.loads(c["units"])
            hs = [u[2] for u in units if u[0] in ("hero", "sub")]
            if (c["seed"] != seed or [u[1] for u in units if u[0] == "hero"] != order
                    or pair is None or (c["artifact_id"], c["artifact_level"]) != tuple(pair)
                    or (winner["slots"] is not None and list(winner["slots"]) not in (hs, [u[2] for u in units]))):
                continue
            hashes.setdefault(c["input_hash"], c)
        if not hashes:
            missing = True
        elif len(hashes) > 1:
            ambiguous = True
        else:
            chosen.append(next(iter(hashes.values())))
    if pair is None:
        return "ambiguous", []
    if missing:
        return "missing", []
    if ambiguous:
        return "ambiguous", []
    wins = sum(c["result"] == 1 for c in chosen)
    damage = sum(c["damage"] or 0 for c in chosen)
    if (wins, damage) != (winner["wins"], winner["damage"]):
        return "stored outcome differs", []
    return "matched", [{k: c[k] for k in (*_COLS.replace(" ", "").split(","), "seed")} for c in chosen]


def select(db, folder, min_wins, stages, engine):
    """The selection of the saved winners: a dict of the counts (files, unreadable, entries, linked, no_run, on_engine,
    with_team, without_team, battles) and `teams` ([(entry, run_id, winner)]). An entry whose run carries `engine` is
    counted `on_engine` and not selected; `stages` (a list, may be empty) keeps only those stages."""
    entries, files, unreadable = saved_entries(folder)
    runs = runs_by_file(db)
    out = {"files": files, "unreadable": unreadable, "bad_docs": 0, "entries": len(entries), "linked": 0, "no_run": 0,
           "on_engine": 0, "with_team": 0, "without_team": 0, "battles": 0, "teams": [], "all_entries": entries}
    for e in entries:
        run = runs.get(e["file"])
        if run is None:
            out["no_run"] += 1
            continue
        out["linked"] += 1
        if run[1] == engine:
            out["on_engine"] += 1
            continue
        if stages and e["stage"] not in stages:
            continue
        try:
            win = winners(e["doc"], min_wins)
        except (KeyError, TypeError):  # a stage document without a usable ranking: neither with nor without a team
            out["bad_docs"] += 1
            continue
        if win:
            out["with_team"] += 1
        else:
            out["without_team"] += 1
        n = len(e["inputs"].get("seed_list") or [])
        for w in win:
            out["teams"].append((e, run[0], w))
            out["battles"] += n
    return out


_REPLAYED = ("same", "differ", "result")
_FAIL = {"other pack": "other pack", "not rebuilt": "not rebuilt", "not logged": "not logged",
         "hash differs": "hash differs", "raises": "raises", "other error": "raises"}


def _positive(text):
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return n


def _play_result(db, group, pack):
    """Replay the matched rows of one result (`group`: [(winner, verdict, rows)]); returns {battle_key: (kind, line)}."""
    todo, out = [], {}
    for _, _, rows in group:
        for r in rows:
            if r["pack_hash"] != pack:
                out[r["battle_key"]] = ("other pack", None)
            else:
                todo.append(r)
    if todo:
        for row, kind, _, line in replay(SimpleNamespace(db=db), todo):
            # a stored error that errors again with the same text is an unchanged outcome
            out[row["battle_key"]] = ("same" if kind == "same error" else kind, line)
    return out


def _how(stored, new):
    """Why a replayed battle is not `same`: result (the result differs), else damage, else seconds. These three
    partition the `differ` battles."""
    if stored["result"] != new["result"]:
        return "result"
    return "damage" if stored["damage"] != new["damage"] else "seconds"


def _team_report(w, verdict, rows, played):
    """One team's record: the verdict of the match, saved wins/damage, and (matched) per battle kind and new outcome."""
    t = {"order": list(w["order"]), "slots": w["slots"], "artifact": w["artifact"], "level": w["level"],
         "match": verdict, "saved_wins": w["wins"], "saved_damage": w["damage"], "battles": [], "verdict": "not matched",
         "new_wins": None, "new_damage": None, "same": False, "flips": 0}
    if verdict != "matched":
        return t
    kinds = []
    for r in rows:
        kind, line = played[r["battle_key"]]
        kinds.append(kind)
        t["battles"].append({"seed": r["seed"], "key": r["battle_key"][:12], "kind": kind,
                             "stored": {"result": r["result"], "damage": r["damage"], "battle_secs": r["battle_secs"]},
                             "new": None if line is None else {"result": line["result"], "damage": line["damage"],
                                                               "battle_secs": line["battle_secs"]}})
    t["same"] = all(k == "same" for k in kinds)
    if not all(k in _REPLAYED for k in kinds):
        t["verdict"] = "not re-checked"
        return t
    stored = sum(r["result"] == 1 for r in rows)
    t["flips"] = sum((b["stored"]["result"] == 1) != (b["new"]["result"] == 1) for b in t["battles"])
    new = sum(b["new"]["result"] == 1 for b in t["battles"])
    t["new_wins"] = new
    t["new_damage"] = sum(b["new"]["damage"] or 0 for b in t["battles"])
    t["verdict"] = "kept" if new == stored else "more" if new > stored else "lost" if new == 0 else "fewer"
    return t


def _result_verdict(teams):
    if any(t["verdict"] not in ("kept", "fewer", "lost", "more") for t in teams):
        return "incomplete"
    saved, new = max(t["saved_wins"] for t in teams), max(t["new_wins"] for t in teams)
    return ("still won" if new >= 1 else "no longer won") if saved >= 1 else ("newly won" if new >= 1 else "never won")


def _replay_report(db, groups, pack, n_battles):
    """Replay `groups` ([(entry, run_id, [(winner, verdict, rows)])]); returns (results, lines)."""
    results, bk = [], dict.fromkeys(("other pack", "not rebuilt", "not logged", "hash differs", "raises"), 0)
    replayed = same = 0
    how = dict.fromkeys(("result", "damage", "seconds"), 0)
    win_loss = loss_win = 0  # among the battles whose result differs
    for e, run_id, group in groups:
        played = _play_result(db, group, pack)
        teams = [_team_report(w, v, rows, played) for w, v, rows in group]
        for t in teams:
            for b in t["battles"]:
                if b["kind"] in _REPLAYED:
                    replayed += 1
                    if b["kind"] == "same":
                        same += 1
                        continue
                    h = _how(b["stored"], b["new"])
                    how[h] += 1
                    if h == "result":
                        win_loss += b["stored"]["result"] == 1 and b["new"]["result"] != 1
                        loss_win += b["stored"]["result"] != 1 and b["new"]["result"] == 1
                else:
                    bk[_FAIL[b["kind"]]] += 1
        results.append({"entry": e, "run_id": run_id, "teams": teams, "verdict": _result_verdict(teams)})
    done = [t for r in results for t in r["teams"] if t["verdict"] in ("kept", "fewer", "lost", "more")]
    tc = {k: sum(t["verdict"] == k for t in done) for k in ("kept", "fewer", "lost", "more")}
    rc = {k: sum(r["verdict"] == k for r in results)
          for k in ("still won", "no longer won", "newly won", "never won", "incomplete")}
    every = sum(max(t["new_wins"] for t in r["teams"]) == len(r["entry"]["inputs"].get("seed_list") or [])
                for r in results if r["verdict"] == "still won")
    total = sum(len(r["teams"]) for r in results)
    lines = [f"battles replayed: {replayed} of {n_battles} (other pack {bk['other pack']}, not rebuilt "
             f"{bk['not rebuilt']}, not logged {bk['not logged']}, hash differs {bk['hash differs']}, raises "
             f"{bk['raises']}); same as stored {same}; result differs {how['result']} (win->loss {win_loss}, "
             f"loss->win {loss_win}), damage only {how['damage']}, seconds only {how['seconds']}",
             f"teams re-checked: {len(done)} of {total}: wins kept {tc['kept']}, fewer {tc['fewer']}, lost "
             f"{tc['lost']}, more {tc['more']}; every battle the same {sum(t['same'] for t in done)}; "
             f"flips {sum(t['flips'] > 0 for t in done if t['verdict'] == 'kept')}",
             f"results: {len(results) - rc['incomplete']} re-checked; still won {rc['still won']} (best team wins "
             f"every seed {every}), no longer won {rc['no longer won']}, newly won {rc['newly won']}, never won "
             f"{rc['never won']}, incomplete {rc['incomplete']}"]
    return results, lines, len(done) == total


def _verbose(r):
    e, teams = r["entry"], r["teams"]
    n = len(e["inputs"].get("seed_list") or [])
    new = [t["new_wins"] for t in teams if t["new_wins"] is not None]
    counts = {k: sum(t["verdict"] == k for t in teams) for k in ("kept", "fewer", "lost", "more")}
    return (f"stage {e['stage']} {e['file']}: saved best {max(t['saved_wins'] for t in teams)} of {n}, new best "
            f"{max(new) if new else 'none'} of {n}; teams kept {counts['kept']}, fewer {counts['fewer']}, lost "
            f"{counts['lost']}, more {counts['more']}; {r['verdict']}")


def _json_doc(engine, pack, args, results):
    return {"engine_digest": engine, "pack_hash": pack,
            "options": {"min_wins": args.min_wins, "stage": args.stage, "limit": args.limit},
            "results": [{"file": r["entry"]["file"], "stage": r["entry"]["stage"], "run_id": r["run_id"],
                         "run_engine_digest": r["run_engine"], "verdict": r["verdict"],
                         "teams": [{"order": t["order"], "slots": t["slots"], "artifact": t["artifact"],
                                    "level": t["level"], "match": t["match"], "verdict": t["verdict"],
                                    "saved_wins": t["saved_wins"], "saved_damage": t["saved_damage"],
                                    "new_wins": t["new_wins"], "new_damage": t["new_damage"],
                                    "battles": t["battles"]} for t in r["teams"]]} for r in results]}


def _min_wins(text):
    n = int(text)
    if n < 0:
        raise argparse.ArgumentTypeError("must be at least 0")
    return n


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.recheck", description="Re-check saved lineup winners (report only)")
    ap.add_argument("--dir", help="saved results folder (default: <work>/lineup)")
    ap.add_argument("--history", help="history folder (default: GAMELAB_HISTORY_DIR, else <work>/history)")
    ap.add_argument("--min-wins", type=_min_wins, default=1, help="teams with at least this many wins (default 1)")
    ap.add_argument("--stage", type=int, action="append", default=[], help="only this stage (repeatable)")
    ap.add_argument("--plan", action="store_true", help="count what would be re-checked, play nothing")
    ap.add_argument("--limit", type=_positive, help="replay only the first N selected results that have a team")
    ap.add_argument("--json", dest="json_path", help="write the verdicts to this file (outside the repository)")
    ap.add_argument("--verbose", action="store_true", help="one line per result")
    args = ap.parse_args(argv)
    if not os.environ.get("GAMELAB_WORK_DIR"):
        from gamelab.paths import hotupdate_work_dir
        hot = hotupdate_work_dir()
        if hot.is_dir():
            os.environ["GAMELAB_WORK_DIR"] = str(hot)
    from gamelab.paths import InsideRepoError, ensure_outside_repo, work_dir
    json_path = None
    if args.json_path and args.plan:
        print("--json writes the replay report: it cannot be combined with --plan", file=sys.stderr)
        return 2
    if args.json_path:
        try:
            json_path = ensure_outside_repo(Path(args.json_path).expanduser())
        except InsideRepoError as e:
            print(str(e).splitlines()[0], file=sys.stderr)
            return 2
    folder = ensure_outside_repo(Path(args.dir)) if args.dir else work_dir("lineup")
    if not folder.is_dir():
        print(f"no saved results folder: {folder}", file=sys.stderr)
        return 2
    path = history.history_dir(args.history, cli=True) / "battles.db"
    if not path.is_file():
        print(f"no history store: {path}", file=sys.stderr)
        return 2
    if json_path is not None:
        bad = None
        for label, base in (("saved results", folder.resolve()), ("history", path.parent.resolve())):
            if json_path == base or base in json_path.parents:
                bad = f"--json {json_path} is inside the {label} folder {base}: refusing to overwrite it"
        if bad is None and json_path.is_dir():
            bad = f"--json {json_path} is a directory"
        elif bad is None and not json_path.parent.is_dir():
            bad = f"--json {json_path}: {json_path.parent} is not an existing directory"
        if bad:
            print(bad, file=sys.stderr)
            return 2
    engine = history.engine_digest()
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    try:
        sel = select(db, folder, args.min_wins, args.stage, engine)
        have = {e["stage"] for e in sel["all_entries"]}
        for s in args.stage:
            if s not in have:
                print(f"--stage {s}: no saved result has that stage", file=sys.stderr)
                return 2
        templates, tally, matched = {}, {"matched": 0, "missing": 0, "ambiguous": 0, "stored outcome differs": 0}, []
        for e, run_id, w in sel["teams"]:
            if run_id not in templates:
                templates[run_id] = template_artifact(db, run_id)
            verdict, rows = team_rows(db, run_id, w, e["inputs"].get("seed_list") or [], templates[run_id],
                                     e["stage"])
            tally[verdict] += 1
            matched.append((e, run_id, w, verdict, rows))
        groups = []  # the results with a team, in selection order: (entry, run_id, [(winner, verdict, rows)])
        for e, run_id, w, verdict, rows in matched:
            if groups and groups[-1][0] is e:
                groups[-1][2].append((w, verdict, rows))
            else:
                groups.append((e, run_id, [(w, verdict, rows)]))
        if args.limit:
            groups = groups[:args.limit]
        out_lines, results, all_done = [], [], True
        if not args.plan:
            n_battles = sum(len(g[0]["inputs"].get("seed_list") or []) * len(g[2]) for g in groups)
            pack = lineup.pack_hash()
            results, out_lines, all_done = _replay_report(db, groups, pack, n_battles)
            engines = {r[0]: r[1] for r in runs_by_file(db).values()}
            for r in results:
                r["run_engine"] = engines.get(r["run_id"])
    finally:
        db.close()
    t = len(sel["teams"])
    stage_part = f", --stage {' '.join(str(s) for s in args.stage)}" if args.stage else ""
    print(f"saved results: {sel['files']} files; unreadable {sel['unreadable']}; stage documents unreadable "
          f"{sel['bad_docs']}; stage entries {sel['entries']}")
    print(f"with a finished lineup run in the store: {sel['linked']}; no stored run: {sel['no_run']}; "
          f"already on engine {engine}: {sel['on_engine']}")
    print(f"selected by --min-wins {args.min_wins}{stage_part}: {sel['with_team']} results with a team, "
          f"{sel['without_team']} without; {t} teams, {sel['battles']} battles")
    print(f"teams matched to stored battles: {tally['matched']} of {t} (missing {tally['missing']}, ambiguous "
          f"{tally['ambiguous']}, stored outcome differs {tally['stored outcome differs']})")
    if args.limit:
        lt = sum(len(g[2]) for g in groups)
        lb = sum(len(g[0]["inputs"].get("seed_list") or []) * len(g[2]) for g in groups)
        print(f"limited to the first {args.limit} results: {lt} teams, {lb} battles")
    for line in out_lines:
        print(line)
    if args.verbose:
        for r in results:
            print(_verbose(r))
    if json_path is not None and not args.plan:
        with open(json_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(_json_doc(engine, pack, args, results), f, indent=1)
    return 0 if tally["matched"] == t and all_done else 1


if __name__ == "__main__":
    sys.exit(main())
