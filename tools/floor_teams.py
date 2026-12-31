"""The stored teams of a tower floor, played on their own squares with this account's heroes (OPT-73).

    .venv/bin/python -m tools.floor_teams {legend-trial|dura} CAPTURES... --acct NAME --date YYYY-MM-DD --tower T
        --floors A[-B] [--seeds 3] [--fresh 10] [--plan | --verify] [--uid N] [--account-from auto|none|DIR]
        [--out-dir DIR]

Why: a full search of a floor plays thousands of teams, all on the template's squares. The server's records of the floor name
a few teams that won it, with the square of every unit. Playing just those costs some ten battles a floor, and it is the only
step that tries the squares the winners used. It is no search: a floor where no stored team wins is not shown to be lost.

The battle is the one `tools.lineup --battle` plays: every part of the setup is that module's own function (the account, the
template, the pets, the NPCs, the squares, `lineup._play_slots`), and nothing of it is changed here. `--verify` proves it: the best row of
each floor file `tools.lineup` saved for this login, pack and template is played again on the file's seeds, and wins and damage
must be equal. The formations come from `tools.lineup_seeds.load_formations`, which knows where a machine keeps them, and
`tools.lineup_seeds.candidates` fits them to the account.

The floor's own units are not the team's: a record holds the NPCs of the field, and in a battle of pattern Defend (Dura towers
1 and 6) the unit the team protects, as static units on their squares (MEASURED: 300 of 300 stored records of those towers hold
the latter, 0 of 300 lists of the server a unit there). The engine or `lineup._battle` adds them again, so they are left out of the
formation and their squares are kept free (`lineup.field_npcs`, `lineup.defend_squares`). ASSUMED until `--verify` has compared a
floor of these towers.

A formation counts under one case: `ok`; `npc_unit` (it fields a hero that is the unit of an NPC of the floor, which the client
marks unusable); `bad_field` (the floor has no squares for the template's units); else the cases of `tools.records.fit` and
`multi_team`. The artifact played is the template's: the stored formations here name none (ASSUMED to matter little).

Seeds: the first are those of `tools.lineup --seeds N`. A team that wins all of them plays the fresh ones too, which no search
has seen (`tools.winprob.fresh_seeds`). A team is `sure` when it won every first seed and every one of at least MIN_FRESH fresh
ones; a battle the host could not finish is no win.

Result: `<modes folder>/floor-teams-<mode>-<date>-t<T>-f<F>.json`, in the shape of `tools.lineup --json`, one file per floor
that has a candidate. A file of the same setup and formations is not played again; one of another setup or other formations is named
and left as it is (another `--date` makes a new one). The floor ladder of `tools.modes` does not read these files.
`--out-dir` puts the files in another folder, for one below the modes folder that no reader looks into; a floor saved in either
folder is not played again, unless a battle of it ended in a host error: that floor is played and its file replaced.

Exit: 0; 1 when `--verify` finds a difference or nothing to compare, or the account has no template; 2 bad use, an unknown floor,
or formations that cannot be used.
"""
import argparse
import contextlib
import copy
import io
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

from gamelab import luajit
from gamelab.paths import InsideRepoError, ensure_outside_repo, work_dir
from gamelab.sim import search_key
from tools import accounts, lineup, lineup_seeds, modes

MODES = ("legend-trial", "dura")
MIN_FRESH = 10   # fresh seeds a team must win, all of them, to be called sure
SETUP = ("uid", "login_ms", "state", "pack_hash", "template_hash", "ults", "engine")


class Refused(ValueError):
    """Bad use that only the config or the account can show; exit 2."""


def parse_floors(text):
    """`A` or `A-B` -> range(A, B + 1); ValueError for anything else."""
    m = re.fullmatch(r"([1-9][0-9]*)(?:-([1-9][0-9]*))?", text)
    if m is None or int(m[2] or m[1]) < int(m[1]):
        raise ValueError(f"--floors {text!r}: expected A or A-B, whole numbers from 1, the lower first")
    return range(int(m[1]), int(m[2] or m[1]) + 1)


def play(cands, first, fresh, battle):
    """([row per candidate], battles): each of `cands` (`lineup_seeds.Candidate`) on the seeds `first`, and on `fresh` when it
    won all of those. `battle(order, slots, seed)` -> (result, damage); only result 1 is a win, None is a host error. A row:
    cand, wins, seeds, damage and host_errors over all its battles, first and fresh ([wins, seeds]; fresh None when not played),
    sure."""
    rows, battles = [], 0
    for c in cands:
        got, parts = [], []
        for seeds in (first, fresh):
            if not seeds or (parts and parts[0][0] < len(first)):
                parts.append(None)
                continue
            part = [battle(c.order, c.slots, s) for s in seeds]
            got += part
            parts.append([sum(r == 1 for r, _ in part), len(part)])
        battles += len(got)
        a, b = parts
        rows.append({"cand": c, "wins": sum(r == 1 for r, _ in got), "seeds": len(got), "damage": sum(d or 0 for _, d in got),
                     "host_errors": sum(r is None for r, _ in got), "first": a, "fresh": b,
                     "sure": a[0] == a[1] and b is not None and b[0] == b[1] >= MIN_FRESH})
    return rows, battles


def stage_doc(group, rule, line, start, rows, cases, forms):
    """The `stages` entry of a floor. `rows`: `play`'s, each with the whole placement added (`slots` and `pets` as lineup saves
    them). A team's squares are on its `placed` row only: `tools.starts` takes those of a `ranking` row for the default ones."""
    best = {}
    for r in rows:   # per hero set the best candidate, the first of equals
        key = tuple(sorted(r["cand"].order))
        if key not in best or search_key.row_key(r) > search_key.row_key(best[key]):
            best[key] = r
    ranked = sorted(best.items(), key=lambda kv: search_key.row_key(kv[1]), reverse=True)

    def score(r):
        return {k: r[k] for k in ("wins", "seeds", "damage")}
    return {"line": line, "name": str(group), "group": group, "rule": rule, "start": start,
            "ranking": [{"team": list(t), **score(r)} for t, r in ranked],
            "placed": [{"team": list(t), "order": list(r["cand"].order), **score(r), "orders": 0, "battles": r["seeds"],
                        "slots": r["slots"], "pets": r["pets"], "sure": r["sure"]} for t, r in ranked],
            "formations": [{"order": list(r["cand"].order), "slots": r["slots"], "pets": r["pets"], "sources": r["cand"].sources,
                            **score(r), "host_errors": r["host_errors"], "first": r["first"], "fresh": r["fresh"], "sure": r["sure"]}
                           for r in rows],
            "records": {"formations": sum(cases.values()), "cases": dict(sorted(cases.items())), "forms": forms}}


def setup_of(inputs):
    """What of a saved file's `inputs` must be equal for its battles to be this run's (SETUP)."""
    account = inputs.get("account") or {}
    return {k: account.get(k) if k in ("uid", "login_ms", "state") else inputs.get(k) for k in SETUP}


def same_setup(inputs, today):
    """Whether a saved file was played with this run's account, login, pack, template, ults and engine (`today`: `setup_of` of this run),
    and without a what-if."""
    return not inputs.get("what_if") and setup_of(inputs) == setup_of(today)


def verify_rows(doc):
    """(group, rule, row) of the best row of a saved lineup file that names its squares and was played on every seed of the file: a
    `placed` row, else a `ranking` row; None when there is none, or the file does not name what it was played on (`start`)."""
    (stage,) = doc["stages"].values()
    if "start" not in stage:
        return None
    n = len(doc["inputs"]["seed_list"])
    for rows in (stage.get("placed") or (), stage.get("ranking") or ()):
        rows = [r for r in rows if r.get("slots") and r["seeds"] == n]
        if rows:
            return int(stage["group"]), int(stage["rule"]), max(rows, key=search_key.row_key)
    return None


def read_json(path):
    """The document of a saved file of one stage, or None when it cannot be used."""
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        (stage,) = doc["stages"].values()
        return doc if isinstance(doc["inputs"], dict) and isinstance(stage, dict) else None
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        return None


def host_errors(doc):
    """The battles of a saved floor that the host could not finish: such a floor is not done."""
    return sum(f.get("host_errors", 0) for s in doc["stages"].values() for f in s.get("formations", ()))


def floor_rows(lua, mode, tower, floors):
    """{floor: (group, rule)} of the client's config; Refused for a tower or floor it does not have."""
    if mode == "dura":
        towers = {t: {f: (r[0], 0) for f, r in rows.items()} for t, rows in modes.read_idol_config(lua)[1].items()}
    else:
        towers = {t: {f: (r[0], r[1]) for f, r in rows.items()} for t, rows in modes.read_legend_config(lua)[1].items()}
    if tower not in towers:
        raise Refused(f"--tower {tower}: {mode} has the towers {', '.join(map(str, sorted(towers)))}")
    rows = towers[tower]
    gone = [f for f in floors if f not in rows]
    if gone:
        raise Refused(f"--floors: tower {tower} has no floor {gone[0]} ({min(rows)}-{max(rows)})")
    return {f: rows[f] for f in floors}


class Run:
    """The account, the template and the runtime of a run, and per floor what `tools.lineup._main` reads for `--battle`."""

    def __init__(self, args):
        from gamelab.sim import host
        pool, key = host.pool(), modes.codec.request_key()
        self.acc = modes.settle(args, accounts.read_account(args.captures, pool, key, acct=args.acct, uid=args.uid,
                                                            account_from=args.account_from or "auto"))
        self.data, parts = lineup.play_account(self.acc)
        self.account = lineup.account_info(self.acc, parts, self.data)
        self.template_hash = lineup.template_hash(self.acc["data"])
        self.lua = host.new_runtime()
        host.load(self.lua)
        self.hired = accounts.leave_out_expired_hires(self.acc, args.when, cfg=self.lua)
        self.roster = {h.tid: h for h in self.acc["user"].heroes}
        self.tpl_self = host.lua_shape(self.acc["up"].fields[0].self)
        self.fits = {}   # {group: the template its battles are played on}
        art = next((f["fairyID"] for f in self.tpl_self.get("fairies", [])), None)
        level = {f.tid: f.level for f in self.data.self.players[0].fairies}
        self.artifact = [art, level.get(art)] if art else None

    def modes_of(self, rows):
        """Set the mode and the ults of the groups in `rows` {floor: (group, rule)}, which one run plays with one of each."""
        from gamelab.sim import host
        found = {lineup.group_info(self.lua, g) for g, _ in rows.values()}
        if any(m is None or n != 1 for m, n in found):
            raise Refused("a floor's BattleGroup is not in the config, or has more than one field")
        ults = {host.default_ults(self.lua, g)[0] for g, _ in rows.values()}
        if len(found) != 1 or len(ults) != 1:
            raise Refused(f"the floors have different modes {sorted(m for m, _ in found)} or ults {sorted(ults)}: run them separately")
        (self.mode, _), = found
        self.ults, = ults

    def floor(self, group, rule, heroes):
        """{tpl, cells, free (all squares but `held`, front to back), pets, npc_units, held (the squares of the floor's own units)} of
        a floor for teams of `heroes`. ValueError when the floor has no square for a unit of the template, or an NPC of a kind that is not read."""
        cells = lineup.group_cells(self.lua, group)
        npcs = lineup.field_npcs(self.lua, group)
        held = sorted({q for _, _, q in npcs} | set(lineup.defend_squares(self.lua, group)))
        pets = lineup.use_camp_pet(self.lua, rule)
        team, fits, _ = lineup.run_templates(self.lua, copy.deepcopy(self.tpl_self), {group: (group, rule)}, heroes, pets,
                                             {group: held}, {group: cells})
        tpl = self.fits[group] = fits.get(group, team)
        free = lineup.front_to_back(cells, lineup.squares(self.lua, group, held, lineup.group_cells))
        return {"tpl": tpl, "cells": cells, "free": free, "pets": pets, "npc_units": {unit for _, unit, _ in npcs},
                "held": held}

    def candidates(self, group, rule, forms):
        """(floor, candidates, cases) of the stored formations `forms` of a floor."""
        cases = Counter()
        try:
            floor = self.floor(group, rule, lineup_seeds.form_heroes(forms, self.roster))
        except ValueError as e:
            print(f"  group {group}: {e}")
            return None, [], Counter(bad_field=len(forms))
        usable = [f for f in forms if not any(u[0] == "hero" and u[1] in floor["npc_units"] for u in f[4])]
        cases["npc_unit"] = len(forms) - len(usable)
        usable = [(*f[:4], [u for u in f[4] if u[0] != "other" or u[2] not in floor["held"]], *f[5:]) for f in usable]
        tpl, pets_of = floor["tpl"], None
        if tpl["pet_start"] is not None:
            def pets_of(team):
                return lineup.team_pets(self.lua, team, rule, lineup.sub_tids(tpl, team))
        cands, found = lineup_seeds.candidates(usable, tpl, floor["free"], floor["cells"], set(self.roster), sorted(self.roster),
                                               pets_of)
        cases.update(found)
        return floor, cands, +cases

    def start_engine(self):
        """The runtime the battles are played in, once every floor's template is known."""
        # A battle is played on its floor's own template; from `team` the engine only takes the heroes' subordinates, which count
        # for the camp pet (`lineup._team_pets`), so it gets those of every floor.
        team = {**next(iter(self.fits.values())), "subs": {h: units for tpl in self.fits.values() for h, units in tpl["subs"].items()}}
        lineup._init(str(work_dir()), lineup.battle_profile(self.data, self.mode, 0).SerializeToString(), team,
                     {t: h.SerializeToString() for t, h in self.roster.items()}, self.ults, fits=self.fits)

    def battle(self, group, rule):
        """The `battle` of `play` on a floor."""
        def one(order, slots, seed):
            *_, result, damage, _ = lineup._play_slots((group, group, rule, tuple(order), tuple(slots), seed, "transfer"))
            return result, damage
        return one

    def inputs(self, args, group, pets, first, fresh):
        return {"tool": "floor_teams", "captures": [str(c) for c in args.captures], "ults": self.ults, "seeds": len(first),
                "fresh": len(fresh), "seed_list": [*first, *fresh], "size": 5,
                "battle": {"kind": args.mode, "std_level": 0, "mode": self.mode}, "stages": [group], "pets": pets,
                "template_hash": self.template_hash, "pack_hash": lineup.pack_hash(), "account": self.account,
                **luajit.stamp()}


def write(path, doc):
    """Beside the file and moved, so a stopped run leaves no half file."""
    ensure_outside_repo(path)
    tmp = path.with_name(path.name + ".tmp")
    with contextlib.redirect_stdout(io.StringIO()):   # its line would name the temporary file
        lineup.write_json(tmp, doc)
    os.replace(tmp, path)


def cases_text(cases):
    return ", ".join(f"{k} {v}" for k, v in sorted(cases.items())) or "none"


def total_line(floors, stored, first_won, sure, n_fresh, battles):
    fresh = str(sure) if n_fresh >= MIN_FRESH else f"not known (under {MIN_FRESH} fresh seeds)"
    return (f"floors with stored formations {stored} of {floors}; a recorded team wins every first seed on {first_won}; every fresh "
            f"seed too on {fresh}; battles {battles}")


def play_floors(run, args, rows, by_group, first, fresh, out=print):
    """The plan, or the play, of the floors `rows` {floor: (group, rule)}; returns the exit code."""
    folder = Path(args.out_dir) if args.out_dir else modes.results_folder(args)

    def path_of(fl, folder=folder):
        return folder / f"floor-teams-{args.mode}-{args.date_value}-t{args.tower}-f{fl}.json"
    ready, saved, other = {}, {}, []   # ready: {floor: (its setup, candidates, cases, digest of the formations)}
    again = set()                      # the floors whose file is played again and replaced: it has host errors
    cases_all, stored, open_battles = Counter(), 0, 0
    for fl, (group, rule) in rows.items():
        forms = by_group.get(group, [])
        if not forms:
            out(f"  floor {fl}: no stored formation")
            continue
        stored += 1
        floor, cands, cases = run.candidates(group, rule, forms)
        cases_all.update(cases)
        ready[fl] = floor, cands, cases, lineup_seeds.forms_digest(forms)
        text = f"  floor {fl}: {len(forms)} formations ({cases_text(cases)}), {len(cands)} candidates"
        now = run.inputs(args, group, False, first, fresh)
        for path in dict.fromkeys((path_of(fl), path_of(fl, modes.results_folder(args)))):
            doc = read_json(path)
            if (doc and same_setup(doc["inputs"], now) and all(doc["inputs"].get(k) == now[k] for k in ("seeds", "fresh", "seed_list"))
                    and next(iter(doc["stages"].values())).get("records", {}).get("forms") == ready[fl][3]):
                if host_errors(doc):
                    if path == path_of(fl):
                        again.add(fl)
                    continue
                saved[fl] = doc
                break
        if fl in saved:
            text += "; saved"
        elif fl not in again and path_of(fl).exists():
            other.append(path_of(fl).name)
            text += "; not played, a file of another setup or other formations is there"
        elif cands:
            text += "; saved with host errors, played again" if fl in again else ""
            open_battles += len(cands) * len(first)
        out(text)
    n_cands = sum(len(r[1]) for r in ready.values())
    if other:
        out(f"files of another setup or other formations, left as they are: {len(other)} ({', '.join(other)}); another --date makes new ones")
    if args.plan:
        out(f"plan: floors {len(rows)}, with stored formations {stored}; formations {sum(cases_all.values())} ({cases_text(cases_all)}); "
            f"candidates {n_cands}; battles {n_cands * len(first)} first, at most {n_cands * len(fresh)} fresh; "
            f"without a file yet: {open_battles} first")
        return 0
    todo = [fl for fl, r in ready.items() if r[1] and fl not in saved and (fl in again or not path_of(fl).exists())]
    if todo:
        with modes.quiet():
            run.start_engine()
    played = 0
    for fl in todo:
        floor, cands, cases, forms = ready[fl]
        group, rule = rows[fl]
        with modes.quiet():
            got, n = play(cands, first, fresh, run.battle(group, rule))
        played += n
        for r in got:
            c, tpl, cells = r["cand"], floor["tpl"], floor["cells"]
            r["slots"] = [int(q) for q in lineup.full_slots(tpl, c.order, c.slots, c.pets)]
            r["pets"] = lineup.pets_json(tpl, cells, c.order, c.slots, c.pets)
        start = {"artifact": run.artifact, "cells": {str(q): list(xy) for q, xy in cells.items()}}
        doc = {"inputs": run.inputs(args, group, floor["pets"], first, fresh),
               "stages": {str(group): stage_doc(group, rule, args.mode, start, got, cases, forms)}}
        write(path_of(fl), doc)
        saved[fl] = doc
        won = [r for r in got if r["first"][0] == r["first"][1]]
        best = max((r["fresh"][0] for r in won if r["fresh"]), default=None)
        errors = sum(r["host_errors"] for r in got)
        out(f"  floor {fl}: {len(got)} candidates, {len(won)} win every first seed"
            + (f", best fresh {best} of {len(fresh)}" if best is not None else "") + (f"; {errors} host errors" if errors else ""))
    forms = [next(iter(d["stages"].values()))["formations"] for d in saved.values()]
    out(total_line(len(rows), stored, sum(any(r["first"][0] == r["first"][1] for r in f) for f in forms),
                   sum(any(r["sure"] for r in f) for f in forms), len(fresh), played))
    return 0


def verify(run, args, rows, out=print):
    """`--verify`: the exit code."""
    folder, todo, left = modes.results_folder(args), [], 0
    for fl, (group, rule) in rows.items():
        now = run.inputs(args, group, False, [], [])
        for path in sorted(folder.glob(f"{args.mode}-*-t{args.tower}-f{fl}.json")):
            doc = read_json(path)
            try:
                row = verify_rows(doc) if doc and same_setup(doc["inputs"], now) else None
            except (KeyError, TypeError, ValueError, AttributeError):
                row = None
            if row is None or row[:2] != (group, rule):
                left += 1
                continue
            todo.append((fl, path.name, group, rule, row[2], doc["inputs"]["seed_list"]))
    equal, wrong = 0, []
    for _, name, group, rule, row, seeds in todo:
        order = tuple(row.get("order") or row["team"])
        run.fits.clear()
        if set(run.floor(group, rule, sorted(order))["held"]) & set(row["slots"]):
            wrong.append(name)
            continue
        with modes.quiet():
            run.start_engine()
            battle = run.battle(group, rule)
            got = [battle(order, row["slots"], s) for s in seeds]
        wins, damage = sum(r == 1 for r, _ in got), sum(d or 0 for _, d in got)
        if (wins, damage) == (row["wins"], row["damage"]):
            equal += 1
        else:
            out(f"  differs: {name}: saved {row['wins']} wins, damage {row['damage']}; played {wins} wins, damage {damage}")
    if wrong:
        out(f"saved files with a unit on a square of the floor's own units, which count as not reproduced: {len(wrong)} ({', '.join(wrong)})")
    if left:
        out(f"saved files not compared (another login, pack, template or group, or no squares): {left}")
    out(f"verify: {equal} of {len(todo)} saved rows reproduce (wins and damage), on {len({t[0] for t in todo})} of {len(rows)} floors")
    return 0 if todo and equal == len(todo) else 1


def parser():
    ap = argparse.ArgumentParser(prog="tools.floor_teams", description=__doc__.splitlines()[0], allow_abbrev=False)
    ap.add_argument("mode", choices=MODES)
    ap.add_argument("captures", nargs="+", help="capture stream folders (tools.pcap_streams output)")
    accounts.add_argument(ap)
    ap.add_argument("--uid", type=int, default=None, help="as tools.lineup")
    ap.add_argument("--account-from", action="append", default=None, metavar="auto|none|DIR", help="as tools.lineup")
    ap.add_argument("--date", required=True, metavar="YYYY-MM-DD", help="UTC date: names the files and judges the hired heroes")
    ap.add_argument("--tower", type=int, required=True, metavar="T")
    ap.add_argument("--floors", required=True, metavar="A[-B]")
    ap.add_argument("--seeds", type=int, default=3, help="first seeds, those of tools.lineup (default 3)")
    ap.add_argument("--fresh", type=int, default=10, help="fresh seeds for a team that wins every first one (default 10)")
    ap.add_argument("--out-dir", default=None, metavar="DIR",
                    help="where the result files go (default: the account's modes folder); outside the repository")
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--plan", action="store_true", help="count the formations and the battles, play nothing")
    what.add_argument("--verify", action="store_true", help="play the best row of each saved file of these floors again and compare")
    return ap


def main(argv=None):
    ap = parser()
    args = ap.parse_args(argv)
    if args.acct is not None and args.uid is not None:
        ap.error("--acct and --uid are exclusive: give an account name or a uid")
    if args.seeds < 1 or args.fresh < 0:
        ap.error("--seeds must be 1 or more and --fresh 0 or more")
    if args.out_dir is not None and (args.verify or not args.out_dir):
        ap.error("--out-dir needs a folder, and does not go with --verify, which writes no file")
    try:
        floors = parse_floors(args.floors)
        args.date_value = modes.parse_date(args.date)
        lineup.check_account_from(args.account_from)
    except ValueError as e:
        ap.error(str(e))
    args.when = modes.day_ts(args.date_value)
    from gamelab.sim import host
    from gamelab.sim.rng import battle_seeds
    from tools import record_file, winprob
    if not host.available():
        sys.exit(f"no decoded pack in {host.igame_dir()}: run tools.decode_pkg (or set GAMELAB_WORK_DIR)")
    try:
        run = Run(args)
    except ValueError as e:
        modes.refuse(e)
    try:
        ensure_outside_repo(args.out_dir or modes.results_folder(args))
        rows = floor_rows(run.lua, args.mode, args.tower, floors)
        run.modes_of(rows)
        lineup.print_account(run.account, run.acc["note"])
        if run.mode == 75:
            print("UNVERIFIED: mode 75 has no reference battle")
        print(f"{args.mode} tower {args.tower}, floors {args.floors}: mode {run.mode}, ults {run.ults}, artifact the template's, "
              f"{len(run.roster)} heroes" + (f", {len(run.hired)} with an ended hire left out" if run.hired else ""))
        for line in accounts.hired_ending_lines(run.acc):
            print(line)
        if args.verify:
            return verify(run, args, rows)
        forms = lineup_seeds.load_formations(sorted({g for g, _ in rows.values()}))
        print(record_file.line(forms))
    except (InsideRepoError, Refused, RuntimeError) as e:
        print(f"floor_teams: {e}", file=sys.stderr)
        return 2
    by_group = {}
    for f in forms:
        by_group.setdefault(f[2], []).append(f)
    first = [run.acc["data"].seed, *battle_seeds(args.seeds - 1)]
    return play_floors(run, args, rows, by_group, first, winprob.fresh_seeds(args.fresh, exclude=first))


if __name__ == "__main__":
    sys.exit(main())
