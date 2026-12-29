"""On which squares, with which pets and artifact, an older mode result was played (WEB-14).

    .venv/bin/python -m tools.starts                  # after every batch of fetched results
    .venv/bin/python -m tools.starts --prove-stages   # the same, and the proof also over the saved stage results
    .venv/bin/python -m tools.starts write --acct NAME [--share K]   # start files for the day's runs: tools/share_starts.py

Why: a result file saved before WEB-14 has no squares on its ranking rows, so its page cannot show what was played. The
squares follow from the run's own inputs: the template it names, its hero pool, and the field. This command asks
`tools.lineup.run_templates`, the function `tools.lineup.main` itself uses, and plays no battle. Per file of
`WORK/modes/<account>/` whose ranking rows have no squares it writes to `WORK/web/mode_starts.json`:

    {"version": 1, "crystals": {"<battle group>": square},     where a Defend battle has its crystal (OPT-76)
     "files": {"<account>/<file>": {"mtime_ns": N, "stages": {"<stage>": {
        "cells": {square: [x, y]} or null,         always asked for, from the pack in use
        "artifact": [id, level or null] or null,   level null: the run took it from a login; `artifact_why` says so
        "teams": {"<hero>-<hero>-...": {"slots": [...], "pets": [{tid, slot, row}]}},   heroes in the row's own order
        "why": "..."}}}}}                          only when the squares are not derived; then no `artifact`, no `teams`

An answer belongs to the file with that `mtime_ns` only. Not derived, each with its reason: another script pack than the
one in use; no hero pool in the file; a template no capture holds; stages of different pet rules; a field without every
square of the template (those runs' code gave other squares, OPT-70); a file searched before the pets followed the rule
(OPT-27, no `pet_search`); a ranking row played on a record's own squares (`records.ranking_own`: the file does not say
which row); a file that changed while it was read. A file whose values have another shape is named with its error and
gets no answer; the others are written.

The proof, in the same run, counts what was derived against what was played: per ranked team the battles of the file's run
in the history store (sites `team` and `record-team`, the ones played on the default squares), per run log in
`WORK/pc-runs/*/log.txt` that saved the file the lines `squares, stage` (number of squares, template's squares) and
`template artifact:`, and per ranked team of a file saved since WEB-14 its own rows. A run log proves the template's squares
and artifact, not a team, so a second line counts the teams by the best source each was held against. When one differs, the first ten are
printed, nothing is written and the exit code is 1. Exit 2: no decoded pack or no modes folder.

`GAMELAB_WORK_DIR` unset: the hot-update pack plays and the files are the main work folder's, as in `tools.web`.
"""
import argparse
import ast
import json
import os
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

from gamelab.web import data, modes
from tools import lineup

FILE, VERSION = "mode_starts.json", 1
CHANGED = "the file changed while it was read"
ODD = (KeyError, AttributeError, TypeError, IndexError, ValueError)  # what a file of another shape raises: named and skipped
SHOW = 10


def load(path):
    """(document, mtime_ns) of a lineup-shaped result file; (None, mtime_ns) for JSON of another shape. Raises OSError or
    ValueError for a file that cannot be read. The time is taken first, so a later write shows as a change."""
    mtime = path.stat().st_mtime_ns
    doc = json.loads(path.read_text(encoding="utf-8"))
    ok = (isinstance(doc, dict) and isinstance(doc.get("inputs"), dict) and isinstance(doc.get("stages"), dict)
          and doc["stages"] and all(isinstance(s, dict) and "group" in s and "rule" in s and isinstance(s.get("ranking"), list)
                                    for s in doc["stages"].values()))
    return (doc if ok else None), mtime


def has_own(doc):
    """Whether the file says itself what it was played on (saved since WEB-14)."""
    return all("start" in s for s in doc["stages"].values())


def pool_of(inputs):
    """The heroes of `inputs.pool` in order, or None."""
    try:
        return [int(t) for t in str(inputs.get("pool") or "").split(",")]
    except ValueError:
        return None


def refusal(doc, pack):
    """Why nothing of the file can be derived, from the file alone; None when it can."""
    inputs = doc["inputs"]
    if inputs.get("pack_hash") != pack:
        return "played on another script pack than the one in use"
    if not pool_of(inputs):
        return "the file does not name its hero pool"
    if inputs.get("pets") and "pet_search" not in inputs:
        return "searched before the pets followed the stage's rule"
    return None


def artifact_of(tpl_self, bt_data, parts):
    """([id, level or None] or None, why the level is None or None): the template's artifact as played. `parts` is the
    file's `account.parts`: with `fairies` "same" (or the template's own) the template's level is the played one."""
    tid = next((f["fairyID"] for f in tpl_self.get("fairies", [])), None)
    if not tid:
        return None, None
    how = str((parts or {}).get("fairies"))
    if how == "same" or how.startswith("template"):
        return [tid, next((f.level for f in bt_data.self.players[0].fairies if f.tid == tid), None)], None
    return [tid, None], "the artifact's level came from the login, and the file does not hold it"


def kept_free(lua, inputs, group, stage):
    """The crystal's square of a Defend group when the run kept its units off it, as a set (OPT-76). `tools.lineup` did not
    always: a file says so in `inputs.battle.crystals`, or by its own squares when it has them and none is the crystal's."""
    kept = ((inputs.get("battle") or {}).get("crystals") or {}).get(str(group))
    if kept is not None:
        return {kept}
    if "start" not in stage:
        return set()
    used = {q for r in stage["ranking"] for q in [*(r.get("slots") or ()), *(p["slot"] for p in r.get("pets") or ())]}
    return set(lineup.defend_squares(lua, group)) - used


def derive(lua, doc, templates, pack):
    """{stage: answer} for one file: `cells`, and either `why` or `artifact`, `teams` and (for the proof, `strip` takes it
    out) `hero_slots`. `templates` {hash: (the template's `self`, its BtData)}. No battle."""
    inputs, stages = doc["inputs"], doc["stages"]
    field = (inputs.get("battle") or {}).get("field")
    rows = {s: (d["group"], d["rule"]) for s, d in stages.items()}
    out, why = {}, refusal(doc, pack)
    for s, (group, _) in rows.items():
        try:
            out[s] = {"cells": lineup.group_cells(lua, group, field or 1)}
        except Exception:  # noqa: BLE001 - a Lua error: the pack in use does not hold this field
            out[s] = {"cells": None}
            why = why or "the pack in use does not hold the field"
    tpl = templates.get(inputs.get("template_hash"))
    if not why and tpl is None:
        why = "no capture holds the template"
    if not why:
        rules = {lineup.use_camp_pet(lua, rule) for _, rule in rows.values()}
        if len(rules) > 1:
            why = "its stages have different pet rules"
    if not why:
        try:
            npcs = {s: lineup.field_npcs(lua, group, field or 1) for s, (group, _) in rows.items()}
            held = {s: kept_free(lua, inputs, group, stages[s]) for s, (group, _) in rows.items()}
            units = {unit for n in npcs.values() for _, unit, _ in n}
            heroes = [h for h in pool_of(inputs) if h not in units]  # as `lineup.main` drops them
            team, fits, _ = lineup.run_templates(lua, tpl[0], rows, heroes, rules.pop(),
                                                 {s: sorted({q for _, _, q in n} | held[s]) for s, n in npcs.items()},
                                                 {s: a["cells"] for s, a in out.items()}, field)
        except ValueError as e:  # TemplateError too
            why = str(e)
    for s, answer in out.items():
        no = why
        if not no and s in fits and "start" not in stages[s]:
            no = "the field does not have every square of the template"
        if not no and "start" not in stages[s] and (stages[s].get("records") or {}).get("ranking_own"):
            no = "a ranked team was played on a record's own squares, and the file does not say which"
        if not no:
            use, teams = fits.get(s, team), {}
            try:
                for r in stages[s]["ranking"]:
                    t = tuple(r["team"])
                    pets = lineup.team_pets(lua, t, rows[s][1], lineup.sub_tids(team, t)) if use["pet_start"] else ()
                    teams[team_key(t)] = lineup.start_json(use, t, pets, answer["cells"])
            except ValueError as e:
                no = str(e)
        if no:
            answer["why"] = no
            continue
        art, level_why = artifact_of(*tpl, (inputs.get("account") or {}).get("parts"))
        answer.update(artifact=art, teams=teams, hero_slots=list(use["hero_slots"]))
        if level_why:
            answer["artifact_why"] = level_why
    return json.loads(json.dumps(out))  # square numbers as strings and lists, as a result file has them


def team_key(heroes):
    return "-".join(str(t) for t in heroes)


def strip(answer):
    return {k: v for k, v in answer.items() if k != "hero_slots"}


def find_templates(want, folders):
    """{hash: (`self`, BtData)} of the templates `want` {hash: name of the capture folder the file gives}: those folders
    first, then every other one of `folders` until all are found (a full scan takes minutes)."""
    from gamelab.server import codec
    from gamelab.sim import host
    named, out = set(want.values()), {}
    for d in sorted(folders, key=lambda d: (d.name not in named, d.name)):
        if set(want) <= set(out):
            break
        for _ms, _n, _dir, _uid, up, bt_data in lineup.scan_captures([d], host.pool(), codec.request_key())[1]:
            h = lineup.template_hash(bt_data)
            if h in want and h not in out:
                out[h] = (host.lua_shape(up.fields[0].self), bt_data)
    return out


# ---- the proof

def same_artifact(ours, tid, level):
    """Whether the derived `[id, level]` (or None) is the played artifact; an unknown level is not compared."""
    if ours is None or not tid:
        return ours is None and not tid
    return ours[0] == tid and (ours[1] is None or ours[1] == level)


def run_of(db, runs, name, inputs):
    """The history run that wrote the file `name`, or None: the newest one of that file name, when it played the file's
    account, template and seeds (two accounts can have a file of one name)."""
    run_id = (runs.get(name) or (None,))[0]
    row = db.execute("SELECT uid, template_hash, seed_list FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    want = ((inputs.get("account") or {}).get("uid"), inputs.get("template_hash"), inputs.get("seed_list"))
    return run_id if row and (row[0], row[1], json.loads(row[2] or "null")) == want else None


def prove_stored(db, run_id, stage, answer):
    """[(team key, whether every stored battle on the default squares equals the answer, what was stored)] for the
    derived teams that have one."""
    played = {}
    for units, art, level in db.execute(
            "SELECT DISTINCT b.units, b.artifact_id, b.artifact_level FROM sightings s JOIN battles b ON b.battle_key = "
            "s.battle_key WHERE s.run_id = ? AND s.stage = ? AND s.site IN ('team', 'record-team')", (run_id, str(stage))):
        units = json.loads(units)
        played.setdefault(team_key(u[1] for u in units if u[0] == "hero"), []).append((units, art, level))
    out = []
    for key, start in answer["teams"].items():
        if key in played:
            ok = all([u[2] for u in units] == start["slots"]
                     and [(u[1], u[2]) for u in units if u[0] == "pet"] == [(p["tid"], p["slot"]) for p in start["pets"]]
                     and same_artifact(answer["artifact"], art, level) for units, art, level in played[key])
            out.append((key, ok, played[key]))
    return out


def read_logs(folder):
    """{"<folder>/<file>": [{account, stage, n, slots, artifact}]}: what each run log of `<folder>/*/log.txt` says of the
    files it saved. A run that saved nothing gives nothing."""
    out = {}
    for path in sorted(Path(folder).glob("*/log.txt")):
        now = {}
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if "; login " in line and ", template " in line:
                now = {"account": line}
            elif m := re.match(r"squares, stage (\S+): (\d+) in the map design, .*; template's (\[[\d, ]*\])$", line):
                now.update(stage=m[1], n=int(m[2]), slots=json.loads(m[3]))
            elif m := re.match(r"template artifact: (\[.*?\]); \d+ owned", line):
                now["artifact"] = next(iter(ast.literal_eval(m[1])), (None, None))[:2]
            elif m := re.match(r"saved (\S+\.json)$", line):
                if {"account", "stage", "artifact"} <= set(now):
                    out.setdefault("/".join(re.split(r"[\\/]", m[1])[-2:]), []).append(now)
                now = {}
    return out


def prove_logs(records, stage, answer, account):
    """[(what, equal, the log's record)] for the log records of this file's own run (the login and template times) and
    `stage`."""
    times = [f"{k} {lineup.ms_text(account.get(k + '_ms'))} " for k in ("login", "template")]
    return [("run log", r["n"] == len(answer["cells"]) and r["slots"] == answer["hero_slots"][:len(r["slots"])]
             and same_artifact(answer["artifact"], *r["artifact"]), r)
            for r in records if r["stage"] == str(stage) and all(t in r["account"] for t in times)]


def prove_own(stage_doc, answer):
    """[(team key, equal, the file's own row)] for the ranking rows that have squares (saved since WEB-14)."""
    start, out = stage_doc["start"], []
    ok = start["cells"] == answer["cells"] and same_artifact(answer["artifact"], *(start["artifact"] or (None, None)))
    for r in stage_doc["ranking"]:
        if "slots" in r:
            own = {"slots": r["slots"], "pets": r["pets"]}
            out.append((team_key(r["team"]), ok and own == answer["teams"][team_key(r["team"])], own))
    return out


class Proof:
    """The counts of the three sources and the differing cases."""

    def __init__(self, db, logs):
        self.db, self.logs = db, logs
        self.runs = data.runs_by_file(db) if db else {}
        self.n, self.of, self.bad, self.teams = Counter(), Counter(), [], Counter()

    def add(self, source, name, stage, cases, answer):
        for what, ok, played in cases:
            self.of[source] += 1
            self.n[source] += bool(ok)
            if not ok:
                mine = answer["teams"].get(what) or {"hero_slots": answer["hero_slots"]}
                self.bad.append(f"{source}: {name} stage {stage} {what}: played {played}; "
                                f"derived {mine}, artifact {answer['artifact']}")

    def check(self, name, doc, answers):
        run_id = run_of(self.db, self.runs, name.split("/")[-1], doc["inputs"]) if self.db else None
        for s, a in answers.items():
            if "why" in a:
                continue
            stored = prove_stored(self.db, run_id, s, a) if run_id else []
            logs = prove_logs(self.logs.get(name, ()), s, a, doc["inputs"].get("account") or {})
            own = prove_own(doc["stages"][s], a) if "start" in doc["stages"][s] else []
            for source, cases in (("stored battles", stored), ("run logs", logs), ("the result's own squares", own)):
                self.add(source, name, s, cases, a)
            battle, row = ({c[0] for c in cases} for cases in (stored, own))
            self.teams.update("battle" if t in battle else "own" if t in row else "log" if logs else "none" for t in a["teams"])

    def line(self):
        parts = ", ".join(f"{k} {self.n[k]:,} of {self.of[k]:,}"
                          for k in ("stored battles", "run logs", "the result's own squares"))
        t = self.teams
        return (f"teams derived: {sum(t.values()):,}; held against a stored battle {t['battle']:,}, only against the result's own "
                f"squares {t['own']:,}, only against a run log {t['log']:,} (it proves the template's squares and artifact, not "
                f"the team), against nothing {t['none']:,}\n"
                f"starts: equal to what was played: {sum(self.n.values()):,} of {sum(self.of.values()):,} comparisons ({parts})")


def reasons(prefix, counter):
    return [f"{prefix}: {why}: {n:,}" for why, n in counter.most_common()]


def crystals(lua):
    """{group, as text: square} of every Defend group of the config (`lineup.defend_squares`), for the check of saved teams."""
    groups = lua.eval("""function()
      local out = {}
      for g in pairs(ed.GetBattleSplitIndexMap('BattleGroup')) do
        if ed.lookupBattleConfig('BattleGroup', 'PatternType', g) == ed.EBattlePattern.Defend then out[#out + 1] = g end
      end
      return out
    end""")()
    return {str(g): lineup.defend_squares(lua, g)[0] for g in groups.values()}


def write(path, files, squares):
    """Write the side file whole: a temporary file, then a rename, so a reader never sees half of it."""
    from gamelab.paths import ensure_outside_repo
    path = ensure_outside_repo(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"version": VERSION, "files": files, "crystals": squares}, f, sort_keys=True)
    os.replace(tmp, path)
    return path


def read_all(paths):
    """({name: (path, document, mtime_ns)}, names that cannot be read) of `paths` {name: path}; other shapes left out."""
    out, bad = {}, []
    for name, path in paths.items():
        try:
            doc, mtime = load(path)
        except (OSError, ValueError):
            bad.append(name)
            continue
        if doc is not None:
            out[name] = (path, doc, mtime)
    return out, bad


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["write"]:
        from tools import share_starts
        return share_starts.main(argv[1:])
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--prove-stages", action="store_true",
                    help="also derive for the saved stage results (WORK/lineup), for the proof only: nothing of them is written")
    args = ap.parse_args(argv)
    from gamelab.paths import WORK_DIR_NAME, hotupdate_work_dir, main_checkout, work_dir
    base = work_dir() if os.environ.get("GAMELAB_WORK_DIR") else main_checkout().parent / WORK_DIR_NAME
    if not os.environ.get("GAMELAB_WORK_DIR") and hotupdate_work_dir().is_dir():
        os.environ["GAMELAB_WORK_DIR"] = str(hotupdate_work_dir())
    from gamelab.sim import host
    from tools import history
    root = base / "modes"
    if not root.is_dir() or not host.available():
        print(f"starts: {'no folder ' + str(root) if not root.is_dir() else 'no decoded pack in ' + str(host.igame_dir())}",
              file=sys.stderr)
        return 2
    found, bad = read_all({f"{a}/{f}": root / a / f for a in modes.accounts(root) for f in modes.files(root, a)})
    stages, bad_stages = read_all({f"lineup/{p.name}": p for p in sorted(work_dir("lineup").glob("*.json"))}
                                  if args.prove_stages else {})
    pack = lineup.pack_hash()
    want, odd = {}, {}
    for _, d, _ in (*found.values(), *stages.values()):
        try:
            if not refusal(d, pack):
                want[d["inputs"].get("template_hash")] = str((d["inputs"].get("account") or {}).get("template_capture"))
        except ODD:
            pass  # `answers_of` names the file
    streams = base / "captures" / "streams"
    templates = find_templates(want, [d for d in streams.iterdir() if d.is_dir()] if streams.is_dir() else [])
    lua = host.new_runtime()
    host.load(lua)
    squares = crystals(lua)
    store = history.history_dir(cli=True) / "battles.db"
    db = sqlite3.connect(f"{store.as_uri()}?mode=ro", uri=True) if store.is_file() else None
    try:
        proof = Proof(db, read_logs(base / "pc-runs"))
        files, no, no_stage, n_stage = {}, Counter(), Counter(), 0

        def answers_of(name, doc):
            try:
                answers = derive(lua, doc, templates, pack)
                proof.check(name, doc, answers)
                return answers
            except ODD as e:
                odd[name] = f"{type(e).__name__}: {e}"
                return {}
        for name, (path, doc, mtime) in found.items():
            answers = answers_of(name, doc)
            if answers and not has_own(doc):
                files[name] = {"mtime_ns": mtime, "stages": {s: strip(a) for s, a in answers.items()}}
        for name, (path, doc, _) in stages.items():
            answers = answers_of(name, doc)
            n_stage += len(answers)
            no_stage.update(a["why"] for a in answers.values() if "why" in a)
    finally:
        if db is not None:
            db.close()
    n_old = sum(len(f["stages"]) for f in files.values())
    for name in list(files):
        path, _, mtime = found[name]
        try:
            same = path.stat().st_mtime_ns == mtime
        except OSError:
            same = False
        if not same:  # its answer would be of a file that is gone: left out, the next run takes it
            no[CHANGED] += len(files.pop(name)["stages"])
    no.update(a["why"] for f in files.values() for a in f["stages"].values() if "why" in a)
    for what, names in (("mode", bad), ("stage", bad_stages)):
        if names:
            print(f"{what} files that cannot be read: {len(names)}, first {names[0]}")
    for name, why in odd.items():
        print(f"skipped, the file has another shape: {name}: {why}")
    print("\n".join(reasons("not derived", no)), end="\n" if no else "")
    if args.prove_stages:
        print(f"stage results, for the proof only: derived {n_stage - sum(no_stage.values()):,} of {n_stage:,}")
        print("\n".join(reasons("  not derived", no_stage)), end="\n" if no_stage else "")
    if db is None:
        print(f"no history store ({store}): nothing to compare with stored battles")
    if proof.bad:
        print("\n".join(f"differs: {b}" for b in proof.bad[:SHOW]))
        print("nothing written")
    else:
        print(f"saved {write(base / 'web' / FILE, files, squares)} ({len(files)} files, {len(squares)} squares of a crystal)")
    print(f"{proof.line()}; derived {n_old - sum(no.values()):,}, not derived {sum(no.values()):,}")
    return 1 if proof.bad else 0


if __name__ == "__main__":
    sys.exit(main())
