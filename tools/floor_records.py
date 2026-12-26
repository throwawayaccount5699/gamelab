"""What the server's records of a tower floor are worth to its search, counted from the saved files (OPT-73).

    .venv/bin/python -m tools.floor_records check --acct NAME [--dir HISTORY] [CAPTURES...]

Why: a full search of a Dura's Trials or Legend Trial floor plays every team of the account's pool. The heroes of the
floor's own records are fewer, and the team of the floor below often wins as well. `pool_cut` is that smaller pool; `check`
counts, from the floor files on disk, how often the two cheap ways would have found a winner. It plays no battle.

The formations come from `tools.lineup_seeds.load_formations`, which knows where a machine keeps them; this module has
no file of its own.

What `check` counts:
- A full search is a file without `inputs.ladder` (or of its step `search`) whose first phase played every team of a pool
  larger than the team. Teams that do not fit the field (`left_out`) cannot be played and are not missing. One with host
  errors is counted and named: a battle our host could not finish is no result, so a hero may never have been tried. A
  ladder file without a winner that has host errors was not searched in full.
- A listed winner is a team of the file's `ranking` that wins every seed. A file lists the best teams only, so both "a listed
  winner" counts are lower bounds. The placed teams are not counted: the cheap steps play the template's squares.
- A carry pair is a full search and the saved file of the floor below it, of one tower, day, login, state and pack. The team
  must be listed in the same hero order, because the order decides the squares.
- Battles are those of the first phase and of the ranking's seeds, on both sides; placement is left out on both. The size
  of the full search's pool is `inputs.ladder.pool` (`of` in a file without it); files that name neither are left out of that comparison and counted.
- Two files share a row when floor, group, login, state, pack, template, ult mode, seeds and team are the same. Such a row
  is the same battles, so wins, damage and time must be equal.
- A record is usable when it has one team whose heroes are all on the roster (no hire that had ended at the roster's
  login) and inside the floor's limits, with a size the count limit accepts.
- "A listed winner inside the cut" asks about our own search's teams, so it cannot show a hero that search left out. The second
  line of a tower does: of its usable records, how many lie wholly inside the pool of the newest full search of the tower, and
  how many owned heroes of the records stand outside it, with the number of records of each. A tower without a full search is
  compared with the pool the command's default gives. A search whose pool holds heroes added for its own floor's records is not
  taken for the tower's pool.
- Without capture folders the default pool is that of the newest login in the folders the newest floor file names. That is not the
  account's newest login when no floor was played since; give the folders to choose them.
- With capture folders each tower says how many usable records lie inside the default pool, and inside the pool a search with
  `--records` plays (`search_pool`); the last must be all of them.

Lines hold counts, and the names of unreadable files and of full searches with host errors. Exit: 0 ok; 1 a ladder file without a winner that was not searched in
full, a shared row that differs, a usable record outside the pool a search plays, or formations that cannot be read; 2 bad use, capture
folders that hold no login of the account, or a folder inside the repository.
"""
import argparse
import json
import re
import sys
from collections import Counter
from math import comb
from pathlib import Path

from gamelab.paths import InsideRepoError, work_dir
from gamelab.sim import host
from gamelab.web import modes as web_modes
from tools import accounts, lineup_seeds, modes

FILE = re.compile(r"(dura|legend-trial)-(\d{4}-\d{2}-\d{2})-t(\d+)-f(\d+)\.json")
LABELS = {"dura": "Dura", "legend-trial": "Legend Trial"}
SIZE = modes.size_of([])  # the team size of a search that names none


def form_heroes(form):
    """The hero ids of a `records.formations` row, in its order."""
    return [u[1] for u in form[4] if u[0] == "hero"]


def pool_cut(pool, forms, size):
    """(cut, counts): the heroes of `pool` that stand in a one-team formation of `forms` (`records.formations` rows), in
    the order of `pool`, so that a search of the cut plays the same battles as one of the pool for the teams they share.
    counts: formations, multi_team (left out), heroes (of the formations used), inside and outside the pool, teams (of `size`
    in the cut)."""
    single = [f for f in forms if f[3] == 1]
    heroes = {h for f in single for h in form_heroes(f)}
    cut = [h for h in pool if h in heroes]
    return cut, {"formations": len(forms), "multi_team": len(forms) - len(single), "heroes": len(heroes),
                 "inside": len(heroes & set(pool)), "outside": len(heroes - set(pool)), "teams": comb(len(cut), size)}


def search_pool(order, default, forms):
    """The heroes of `order` that are in `default` or stand in a one-team formation of `forms`, in the order of `order`: the pool
    of a full search with `--records`."""
    keep = set(default) | {h for f in forms if f[3] == 1 for h in form_heroes(f)}
    return [h for h in order if h in keep]


def _entry(m, doc, uid):
    """The facts of one floor file, or None for a file that is left out (as `modes.legend_files` leaves it out)."""
    inputs = doc["inputs"]
    account = inputs.get("account") or {}
    if inputs.get("what_if") or inputs.get("score", "win") != "win" or account.get("uid", uid) != uid:
        return None
    (group, stage), = doc["stages"].items()
    team, wins, seeds = modes.floor_result(doc)
    pool = [int(h) for h in str(inputs.get("pool") or "").split(",") if h.strip()]
    size, p1 = int(inputs.get("size") or SIZE), int(inputs.get("phase1_seeds") or 1)
    battles = int(stage["phase1"]["battles"])
    left = int((stage.get("left_out") or {}).get("teams", 0))
    ladder = inputs.get("ladder")
    step = None if ladder is None else ladder["step"]
    every = step in (None, "search") and battles > 0 and len(pool) >= size and battles + left * p1 >= comb(len(pool), size) * p1
    state = (account.get("login_ms"), account.get("state"), inputs.get("pack_hash"))
    of = len(pool) if step == "search" else (ladder or {}).get("pool", (ladder or {}).get("of"))
    top = int(inputs.get("top") or 0)
    return {"file": m[0], "mode": m[1], "date": m[2], "tower": int(m[3]), "floor": int(m[4]), "group": int(group), "state": state,
            "conditions": (inputs.get("template_hash"), inputs.get("ults"), tuple(inputs["seed_list"])),
            "pool": pool, "size": size, "team": tuple(team), "won": modes.wins_all((team, wins, seeds), 1), "step": step,
            "own_pool": not (ladder or {}).get("record_heroes"), "every": every, "full": every and len(pool) > size, "host_errors": modes.host_errors(doc),
            "captures": [Path(c).name for c in inputs.get("captures") or ()],
            "battles": battles + sum(int(r["seeds"]) for r in stage["ranking"]),
            "battles_full": None if of is None else comb(int(of), size) * p1 + min(top, comb(int(of), size)) * seeds,
            "rows": {tuple(r["team"]): (r["wins"], r["damage"], r.get("ms")) for r in stage["ranking"]},
            "winners": {tuple(r["team"]) for r in stage["ranking"] if r["wins"] >= seeds > 0}}


def floor_files(folder, uid):
    """(entries, names of the files that cannot be read) of the floor files of both modes in `folder`."""
    files, bad = [], []
    for p in sorted(Path(folder).glob("*.json")):
        m = FILE.fullmatch(p.name)
        if m is None:
            continue
        try:
            e = _entry(m, json.loads(p.read_text(encoding="utf-8")), uid)
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            bad.append(p.name)
            continue
        if e is not None:
            files.append(e)
    return files, bad


def shared_rows(files):
    """(equal, shared): the team rows that two or more files of the same battles hold, and how many of them are equal. The
    time is compared where both files hold it."""
    rows = {}
    for e in files:
        for team, row in e["rows"].items():
            key = (e["mode"], e["tower"], e["floor"], e["group"], e["state"], e["conditions"], team)
            rows.setdefault(key, []).append(row)
    shared = [r for r in rows.values() if len(r) > 1]
    equal = sum(1 for r in shared if len({x[:2] for x in r}) == 1 and len({x[2] for x in r if x[2] is not None}) <= 1)
    return equal, len(shared)


def file_lines(files, by_group):
    """(five lines, the shared-rows line, reasons to fail) of what the floor files say. `by_group`: {battle group: formations}."""
    full = [e for e in files if e["full"]]
    n = {k: sum(e["mode"] == k for e in full) for k in LABELS}
    lines = [f"full searches on file: {len(full)} ({', '.join(f'{LABELS[k]} {v}' for k, v in n.items())}); "
             f"with a team that wins every seed: {sum(e['won'] for e in full)}"]
    failed = [e for e in full if e["host_errors"]]
    lines.append(f"full searches with host errors: {len(failed)}" + (f" ({', '.join(e['file'] for e in failed)})" if failed else ""))
    recorded = [(e, *pool_cut(e["pool"], by_group[e["group"]], e["size"])) for e in full if by_group.get(e["group"])]
    cuts = [(e, cut, c) for e, cut, c in recorded if len(cut) < len(e["pool"])]
    inside = sum(any(set(t) <= set(cut) for t in e["winners"]) for e, cut, _ in cuts)
    lines.append(f"record heroes: floors with stored records {len(recorded)} of {len(full)}; cut smaller than the pool "
                 f"{len(cuts)}; a listed winner inside the cut {inside} of {len(cuts)}; teams in the cuts "
                 f"{sum(c['teams'] for _, _, c in cuts)} against {sum(comb(len(e['pool']), e['size']) for e, _, _ in cuts)} "
                 "in the pools")
    at = {(e["mode"], e["tower"], e["date"], e["state"], e["floor"]): e for e in files}
    pairs = [(low, e) for e in full
             if (low := at.get((e["mode"], e["tower"], e["date"], e["state"], e["floor"] - 1))) and low["team"]]
    lines.append(f"carry: pairs {len(pairs)}; the lower floor's best team is a listed winner above: "
                 f"{sum(low['team'] in e['winners'] for low, e in pairs)} of {len(pairs)}")
    ladder = [e for e in files if e["step"] is not None]
    unsearched = sum(not e["won"] and (not e["every"] or e["host_errors"] > 0) for e in ladder)
    known = [e for e in ladder if e["battles_full"] is not None]
    lines.append(f"ladder files: {len(ladder)}; with a winner {sum(e['won'] for e in ladder)}; without one and not searched "
                 f"in full {unsearched}; battles {sum(e['battles'] for e in known)} against "
                 f"{sum(e['battles_full'] for e in known)} in full"
                 + (f" ({len(ladder) - len(known)} files do not name the full pool's size)" if len(known) < len(ladder) else ""))
    equal, shared = shared_rows(files)
    same = f"same battle, same result: {equal} of {shared} rows that two files of one floor and account state share"
    why = []
    if unsearched:
        why.append(f"{unsearched} ladder files without a winner were not searched in full")
    if equal < shared:
        why.append(f"{shared - equal} shared rows differ")
    return lines, same, why


def read_towers(groups):
    """{mode: {tower: {floor: (group, limits)}}} of the client's config, and `read_units`; None without a decoded pack. The
    limits (`modes.team_limits`) are read for the battle groups in `groups` only, None for the others."""
    if not host.available():
        return None
    lua = host.new_runtime()
    host.load(lua)
    _, dura, _ = modes.read_idol_config(lua)
    _, legend, races, _ = modes.read_legend_config(lua)
    none = {"jobs": frozenset(), "allow": frozenset(), "count": None}
    return {"dura": {t: {f: (r[0], modes.team_limits(lua, r[0]) if r[0] in groups else None) for f, r in rows.items()}
                     for t, rows in dura.items()},
            "legend-trial": {t: {f: (r[0], {**none, "races": frozenset(races.get(r[0], ()))}) for f, r in rows.items()}
                             for t, rows in legend.items()}}, modes.read_units(lua)


def default_pools(files, acct, units, folders=()):
    """A function (mode, limits) -> (every allowed owned hero in the order `tools.modes` searches them, the default pool, which is
    its beginning) on a floor with these limits, from the newest login; None when it cannot be told. The capture `folders`, else
    those the newest floor file was made with. Given folders are read at once; what `accounts.read_account` raises is passed on."""
    given = bool(folders)
    if not given:
        named = [e for e in files if e["captures"]]
        folders = [work_dir("captures") / "streams" / n for n in max(named, key=lambda e: e["date"])["captures"]] if named else []
        folders = [str(p) for p in folders if p.is_dir()]
    cache = {}

    def read():
        keys = host.pool(), modes.codec.request_key()
        acc = accounts.read_account(folders, *keys, acct=acct)
        accounts.leave_out_expired_hires(acc, acc["user_ms"] / 1000)
        return acc, keys
    if given:   # the folders must hold a login of the account themselves; a fetch session of it would hide a wrong folder
        accounts.read_account(folders, host.pool(), modes.codec.request_key(), acct=acct, account_from="none")
    login = read() if given else None

    def pools(mode, lim):
        nonlocal login
        if not folders or login is False:
            return None
        if login is None:
            try:
                login = read()
            except ValueError:   # no login, or not one of this account
                login = False
                return None
        k = mode, modes.limit_key(lim)
        if k not in cache:
            battles, extra = ((modes.DURA_MODE, modes.DURA_EXTRA) if mode == "dura" else (modes.LEGEND_MODE, modes.LEGEND_EXTRA))
            dirs = [*folders, *(str(p) for p in modes.default_state(folders))]
            cache[k] = modes.own_pools(dirs, login[0], *login[1], (None, extra), (battles,), keep=lambda h: modes.allowed(h, lim, units))
        return cache[k]
    return pools


def tower_lines(towers, units, by_group, roster, acct, files=(), pools=lambda mode, lim: None, given=False):
    """(the lines of each tower of each mode, the totals [usable, inside the search pool, inside the default pool]). Without a
    `roster` (or its login time) what is usable is not known. `pools`: `default_pools`, asked only for a tower without a full
    search in `files`, and for every tower when the capture folders were `given`."""
    lines, totals = [], [0, 0, 0]
    now = roster and roster["login_ms"] and roster["login_ms"] / 1000
    for mode, by_tower in towers.items():
        for tower, floors in sorted(by_tower.items()):
            with_records = records = usable = floors_usable = floors_team = inside = in_default = in_search = 0
            newest = max((e for e in files if e["full"] and e["own_pool"] and (e["mode"], e["tower"]) == (mode, tower)),
                         key=lambda e: (e["date"], e["state"][0] or 0), default=None)
            outside, known = Counter(), True
            for group, lim in floors.values():
                forms = by_group.get(group)
                if not forms:
                    continue
                with_records += 1
                records += len(forms)
                if not now:
                    continue
                teams = [form_heroes(f) for f in forms if f[3] == 1]
                heroes = {h for t in teams for h in t}
                out = {h for _, h in web_modes.team_problem_list(heroes, roster, now)}
                mine = {h for h in heroes - out if modes.allowed(h, lim, units)}
                playable = [set(t) for t in teams if t and set(t) <= mine and modes.size_ok(len(t), lim)]
                k = len(playable)
                both = pools(mode, lim) if given or not newest else None
                if given:
                    searched = set(search_pool(*both, forms))
                    in_default += sum(t <= set(both[1]) for t in playable)
                    in_search += sum(t <= searched for t in playable)
                pool = newest["pool"] if newest else both and both[1]
                known = known and pool is not None
                inside += sum(t <= set(pool or ()) for t in playable)
                outside.update(h for t in teams for h in set(t) & mine - set(pool or ()))
                usable += k
                floors_usable += k > 0
                floors_team += len(mine) >= SIZE and modes.size_ok(SIZE, lim)
            head = f"{mode} tower {tower}: floors with records {with_records} of {len(floors)}; records {records}, "
            lines.append(head + (f"usable with the account's own heroes {usable}; floors with a usable record {floors_usable}; "
                                 f"floors whose owned record heroes make a team {floors_team}"
                                 + (f"; inside the default pool {in_default}; inside the search pool {in_search}" if given else "")
                                 if now else
                                 f"usable: not known (tools.web roster --acct {acct})"))
            if now and with_records:
                what = f"pool of the full search of {newest['date']}" if newest else "default pool, no full search on file"
                counts = ", ".join(str(n) for _, n in outside.most_common())
                lines.append(f"  {what}: usable records wholly inside {inside} of {usable}; owned record heroes outside it "
                             f"{len(outside)}" + (f" (in {counts} records)" if outside else "") if known else f"  {what}: not known")
            totals = [x + y for x, y in zip(totals, (usable, in_search, in_default))]
    return lines, totals


def check(acct, uid, history_dir=None, out=print, captures=()):
    """The `check` command; returns the exit code."""
    by_group = {}
    try:
        forms = lineup_seeds.load_formations(None, history_dir)
    except RuntimeError as e:  # the formations of this machine cannot be used; the message says what to do
        print(f"floor_records: {e}", file=sys.stderr)
        return 1
    for f in forms:
        by_group.setdefault(f[2], []).append(f)
    root = work_dir("modes")
    files, bad = floor_files(root / acct, uid)
    if bad:
        out(f"floor files that cannot be read, left out: {len(bad)} ({', '.join(bad)})")
    lines, same, why = file_lines(files, by_group)
    for line in lines[:-1]:
        out(line)
    try:
        config = read_towers(set(by_group))
        text = "no decoded pack"
    except ValueError as e:  # a limit of a kind that is not read here
        config, text = None, str(e)
    if config is None:
        out(f"towers: not counted ({text})")
    else:
        roster = web_modes.read_roster(root, acct)
        try:
            pools = default_pools(files, acct, config[1], captures)
        except ValueError as e:
            print(f"floor_records: {e}", file=sys.stderr)
            return 2
        towers, (usable, searched, default) = tower_lines(*config, by_group, roster, acct, files, pools, bool(captures))
        for line in towers:
            out(line)
        if not captures:
            out("pools: not counted (give the capture folders)")
        elif roster:
            out(f"stored records usable with the account's own heroes: {usable}; wholly inside the pool a search plays: {searched} of "
                f"{usable}; inside the default pool alone: {default} of {usable}")
            if searched < usable:
                why.append(f"{usable - searched} usable records are not inside the pool a search plays")
    out(lines[-1])
    out(same)
    out("check: FAILED: " + "; ".join(why) if why else "check: ok")
    return 1 if why else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools.floor_records", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="command", required=True)
    cp = sub.add_parser("check", help="count what records and carried teams are worth, from the saved floor files")
    accounts.add_argument(cp)
    cp.add_argument("captures", nargs="*", help="capture stream folders of the account, to count the pools of a search")
    cp.add_argument("--dir", default=None, help="history folder (default: GAMELAB_HISTORY_DIR, else <work>/history)")
    args = ap.parse_args(argv)
    acct, uid = accounts.resolve(cp, args.acct)
    try:
        return check(acct, uid, args.dir, captures=args.captures)
    except InsideRepoError as e:
        print(f"floor_records: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
