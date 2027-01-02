"""OPT-26: the server-record formations of a stage's group as placement candidates for tools.lineup, on their own squares.

Why: a record formation played on its own squares wins far more often than a search over the template's squares.

This module is the pure part: read the formations of the asked groups from the history store (`load_formations`), fit
them to this account (`records.fit`) and collapse them to `Candidate`s with the team's pets (`candidates`), and say
what a result built from them depends on (`forms_digest`, `code_digest`, `key_part`, for `stage_pngs.result_key(seed=...)`),
and play and merge them (`stages_to_play`, `score`, `won_stages`, `merge`, `summary_lines`). A candidate keeps
the record's own unit order (the battle `records.play_formations` plays); whether unit order matters once the squares
are explicit is not measured.

The worker functions that play a candidate stay in tools/lineup.py: under `python -m tools.lineup` a pool task defined
in another module that reads the main module's state sees an empty `_W` (`tools.lineup` is a second module object
beside `__main__`; MEASURED in scratch, spawn and fork; `what_if.flip` takes `_play_hero` as an argument for the same
reason). So this module never references the main module's pool state.
"""
import copy
import hashlib
import json
import sqlite3
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

from gamelab.push import LIMIT_SECS
from gamelab.sim import search_key
from tools import history, lineup, records

ROOT = Path(__file__).resolve().parent.parent
SEED_FILES = ("tools/records.py", "tools/lineup_seeds.py")

Candidate = namedtuple("Candidate", "team order slots pets sources")
LOWER, LOWER_STAGES = 300, 10  # the formations of lower stages that a search tries (OPT-82), and of how many stages


def pool_order(heroes, pool):
    """`heroes` as a tuple sorted by (index in `pool`, or len(pool) when absent; then hero id)."""
    pool = list(pool)
    idx = {}
    for i, h in enumerate(pool):
        idx.setdefault(h, i)
    return tuple(sorted(heroes, key=lambda h: (idx.get(h, len(pool)), h)))


def load_formations(groups, path=None):
    """`records.formations` rows of `groups` from the history store; `groups` None means every group. [] when `groups`
    is an empty iterable or the folder has no battles.db; then nothing is created (`records.open_store` would create
    the folder). battles.db is opened read-only (sqlite URI `mode=ro`): nothing is created, altered or migrated, so
    `--plan` and `--history off` leave the store untouched. A store missing the `lineups` or `records` table (never
    written by a records run) gives []. A spool-only folder (`history._spool_only`, the PC) gives the rows of the file of
    tools.record_file, never those of a battles.db there: RuntimeError when it cannot be used. Raises
    gamelab.paths.InsideRepoError for a path inside the repository (history.history_dir)."""
    base = history.history_dir(path, cli=True)
    if groups is not None:
        groups = list(groups)
        if not groups:
            return []
    if history._spool_only(base):
        from tools import record_file
        have = record_file.load(base)
        return [f for g in sorted(have if groups is None else have.keys() & set(groups)) for f in have[g]["forms"]]
    db = base / "battles.db"
    if not db.is_file():
        return []
    con = sqlite3.connect(f"file:{quote(str(db))}?mode=ro", uri=True, timeout=60)
    try:
        return records.formations(SimpleNamespace(db=con), groups)
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return []
        raise
    finally:
        con.close()


def fetched_groups(groups, uid, path=None):
    """The set of `groups` with a live (`live` = 1, a `--live` run) `record_fetches` row (tools.fetch_records) of
    account `uid` in the history store (the account of a session is in `record_fetch_accounts`: the recommend list is
    personal to the asking account, ENV-2). Opened read-only
    (`mode=ro`); empty when the folder, the store or either table is absent. A spool-only folder is read as
    `load_formations` reads it."""
    base = history.history_dir(path, cli=True)
    db = base / "battles.db"
    groups = set(groups)
    if groups and history._spool_only(base):
        from tools import record_file
        return {g for g, got in record_file.load(base).items() if g in groups and uid in got["accounts"]}
    if not groups or not db.is_file():
        return set()
    con = sqlite3.connect(f"file:{quote(str(db))}?mode=ro", uri=True, timeout=60)
    try:
        return {g for g, in con.execute(
                    "SELECT DISTINCT f.grp FROM record_fetches f JOIN record_fetch_accounts a ON a.session = f.session "
                    "WHERE f.live = 1 AND a.uid = ?", (uid,))
                if g in groups}
    except sqlite3.OperationalError as e:
        if "no such table" in str(e) or "no such column" in str(e):
            return set()
        raise
    finally:
        con.close()


def form_heroes(forms, owned):
    """The sorted distinct hero ids of the `hero` units of the single-team forms that are in `owned`."""
    return sorted({u[1] for f in forms if f[3] == 1 for u in f[4] if u[0] == "hero" and u[1] in owned})


def candidates(forms, tpl, free, cells, owned, pool, pets_of=None):
    """([Candidate], {case: count}) for `forms` (`records.formations` rows). A form's case is `multi_team` when its
    teams is not 1, else `records.fit(...)["case"]`, with the team's pets `records._pets(units, owned, pets_of)`
    (`pets_of(team)` -> pet tids; None: no pets, n squares). An `ok` fit gives `order` = the fit's team (the record's
    unit order), `slots` = its slots (n, n + 1 or n + 2 squares), `pets` = the team's pet tids, `team` =
    `pool_order(order, pool)`. Identical (order, slots) collapse into one candidate, `sources` counts them. Sorted by
    (order, slots)."""
    cases = {}
    found = {}
    for f in forms:
        if f[3] != 1:
            case = "multi_team"
            fit = None
        else:
            pets = records._pets(f[4], owned, pets_of)
            fit = records.fit(f[4], tpl, free, cells, owned, pets)
            case = fit["case"]
        cases[case] = cases.get(case, 0) + 1
        if fit is None or case != "ok":
            continue
        key = (tuple(fit["team"]), tuple(fit["slots"]))
        if key in found:
            found[key]["sources"] += 1
        else:
            found[key] = {"pets": tuple(pets), "sources": 1}
    out = [Candidate(pool_order(o, pool), o, s, v["pets"], v["sources"]) for (o, s), v in found.items()]
    return sorted(out, key=lambda c: (c.order, c.slots)), cases


def forms_digest(forms):
    """16 hex characters over the distinct (teams, units) of `forms`: independent of order, ids and sources."""
    distinct = sorted({history.canon([f[3], f[4]]) for f in forms})
    return hashlib.sha256(history.canon(distinct).encode()).hexdigest()[:16]


def code_digest(root=ROOT):
    """Short hash of SEED_FILES under `root`, by relative path and bytes (built like stage_pngs.code_digest)."""
    h = hashlib.sha256()
    for rel in sorted(SEED_FILES):
        h.update(rel.encode() + b"\0" + (Path(root) / rel).read_bytes() + b"\0")
    return h.hexdigest()[:16]


def key_part(forms, seed_max):
    """The `seed` argument of stage_pngs.result_key for --seed-from records; None when there are no formations."""
    if not forms:
        return None
    return {"from": "records", "max": seed_max, "forms": forms_digest(forms), "code": code_digest()}


def prepare(lua, rows, tpl, free, cells, owned, pool, seed_max, path=None):
    """(cands, cases, key_part) for the stages `rows` {stage: (group, rule, line, name)}: the formations of their
    groups (`load_formations`; raises gamelab.paths.InsideRepoError for a store path inside the repository), the
    subordinates of the formations' owned heroes added to `tpl` once (`lineup.add_config_subs`, so a hero outside the
    pool has its unit as the engine's own team has), per stage `candidates` of its group's formations on
    `free[stage]` (every square of the stage, lineup's `free_all`) and `cells[stage]`. `pets_of` of a stage is None
    when `tpl["pet_start"]` is None, else team -> `lineup.team_pets(lua, team, rule, the team's subordinate tids)`.
    Mutates `tpl`. `cands` and `cases` are {stage: ...}."""
    forms = load_formations({r[0] for r in rows.values()}, path)
    lineup.add_config_subs(tpl, lua, form_heroes(forms, owned))
    cands, cases = {}, {}
    for stage, row in rows.items():
        pets_of = None
        if tpl["pet_start"] is not None:
            def pets_of(team, rule=row[1]):
                subs = lineup.sub_tids(tpl, team)
                return lineup.team_pets(lua, team, rule, subs)
        cands[stage], cases[stage] = candidates([f for f in forms if f[2] == row[0]], tpl, free[stage], cells[stage],
                                                owned, pool, pets_of)
    return cands, cases, key_part(forms, seed_max)


def stages_to_play(cands, ranked, place_when, n_seeds):
    """The stages of `cands` {stage: [Candidate]} that have candidates, in `cands` order; with `needed`, only those whose
    best ranked team (`ranked` {stage: [(team, Score)]}, best first) wins fewer than `n_seeds` seeds."""
    out = []
    for stage, cs in cands.items():
        if not cs:
            continue
        top = (ranked.get(stage) or [None])[0]
        if place_when == "needed" and top is not None and top[1].wins >= n_seeds:
            continue
        out.append(stage)
    return out


def _info(cs, cases):
    return {"formations": sum(cases.values()), "cases": dict(cases), "candidates": len(cs),
            "duplicates": sum(c.sources - 1 for c in cs), "played": False, "won": 0, "won_all": 0, "searched": 0,
            "search_better": 0, "new": 0, "replaced": 0, "kept": 0, "lost": 0, "ranking_rows": 0, "battles": 0,
            "orders": []}


def score(ex, play_slots, search_rounds, prog, cands, cases, stages, rows, free, seeds, seed_max, budget, place_when,
          later=0, first=None, first_wins=None):
    """(scored, info): the candidates of `stages` played on their own squares and searched.

    One `ex.map(play_slots, ...)` over every candidate and seed of `stages` (tasks `(stage, group, rule, order, slots,
    seed, "record")`, Progress phase `record`) scores each candidate (a `gamelab.sim.search_key.Score`, OPT-65: wins
    with result 1, the time of the won seeds, damage sum; a host error is a loss). Then the `seed_max` best candidates of each stage (ties to the earlier) start one local search over all
    the stage's squares `free[stage]` (the pet squares move too), all starts in one `search_rounds(ex, starts, prog,
    "record-search")` (phase `record-search`, `budget` placements each); a search result is taken only when its
    score is greater. With `place_when` `needed`, a stage where a candidate wins every seed starts no search. With a `lineup.Held` `first`
    (OPT-82) the candidates that do play its battles, the best first (`first_wins`, of tools/lineup.py), and only one that holds
    counts so; where none does, a search result takes the place of a candidate only when it holds.
    `rows` {stage: (group, rule, line, name)}, `cases` {stage: {case: n}}, `later` the battles still to come after the
    searches (progress only). `play_slots` and `search_rounds` are the ones of tools/lineup.py, passed in (module
    docstring). `scored` is {stage: [(candidate, slots, score, placements, battles)]} for the played stages, in
    candidate order; `info[stage]` exists for the stages of `rows` that have formations. Inputs are not changed."""
    n = len(seeds)
    info = {}
    for stage in rows:
        cs = cands.get(stage, ())
        if sum(cases.get(stage, {}).values()) or cs:
            info[stage] = _info(cs, cases.get(stage, {}))
    play = [s for s in stages if cands.get(s)]
    tasks = [(s, rows[s][0], rows[s][1], c.order, c.slots, seed, "record") for s in play for c in cands[s]
             for seed in seeds]
    if not tasks:
        return {}, info
    pick = {s: min(seed_max, len(cands[s])) for s in play} if seed_max > 0 else {}
    prog.phase("record", len(tasks), later + sum(pick.values()) * (budget or 0) * n, len(tasks))
    results = list(prog.over(ex.map(play_slots, tasks, chunksize=4)))
    scores, slots, k = {}, {}, 0
    for s in play:
        scores[s], slots[s] = [], [c.slots for c in cands[s]]
        for _ in cands[s]:
            part = results[k:k + n]
            k += n
            scores[s].append(search_key.total((r[4], r[5], r[6]) for r in part))
    wins_all = {s for s in play if any(sc.wins >= n for sc in scores[s])}
    done = wins_all if place_when == "needed" else set()
    if first:
        done = first_wins(ex, [(s, *rows[s][:2], cands[s][i].order, cands[s][i].slots)
                               for s in play for i in sorted(range(len(cands[s])), key=lambda i: scores[s][i], reverse=True)
                               if scores[s][i].wins >= n], (), prog, first)[1]
    extra = {s: [0] * len(cands[s]) for s in play}
    starts, owner = [], []
    for s in play:
        if seed_max <= 0 or s in done:
            continue
        best = sorted(range(len(cands[s])), key=lambda i: scores[s][i], reverse=True)[:seed_max]  # ties: the earlier
        for i in best:
            c = cands[s][i]
            starts.append((s, rows[s][0], rows[s][1], c.order, c.slots, free[s], seeds, budget, scores[s][i]))
            owner.append((s, i))
    better = {s: 0 for s in play}
    if starts:
        prog.phase("record-search", len(starts) * (budget or 0) * n, later, len(starts) * n)
        for (s, i), (best_slots, tried) in zip(owner, search_rounds(ex, starts, prog, "record-search")):
            extra[s][i] = len(tried) - 1  # the start's own score was known
            if not tried:  # its first placement came after the win of its stage
                extra[s][i] = 0
                continue
            worth = lineup.worth(first, s, cands[s][i].order, best_slots, tried[best_slots])
            if worth > lineup.worth(first, s, cands[s][i].order, slots[s][i], scores[s][i]) and (worth[0] or not first or s not in wins_all):
                slots[s][i], scores[s][i] = tuple(best_slots), tried[best_slots]
                better[s] += 1
    scored = {}
    for s in play:
        scored[s] = [(c, slots[s][i], scores[s][i], 1 + extra[s][i], (1 + extra[s][i]) * n)
                     for i, c in enumerate(cands[s])]
        inf = info[s]
        inf["played"] = True
        inf["won"] = sum(1 for sc in scores[s] if sc.wins >= 1)
        inf["won_all"] = sum(1 for sc in scores[s] if n and sc.wins >= n)
        inf["searched"] = sum(1 for o in owner if o[0] == s)
        inf["search_better"] = better[s]
        inf["battles"] = sum(e[4] for e in scored[s])
    return scored, info


def won_stages(scored, n_seeds, first=None):
    """The stages of `scored` where some candidate wins every one of `n_seeds` seeds, and holds when there is a `lineup.Held` (set)."""
    return {s for s, es in scored.items() if n_seeds > 0 and any(
        e[2].wins >= n_seeds and (not first or first.sure((s, tuple(e[0].order), tuple(e[1])))) for e in es)}


def seed_winners(db, uid, stage, seeds):
    """[(units, artifact, mean seconds)] of the formations that won every search seed, `seeds` at the least, of one run of this uid
    on a stage, whatever the state, pack or buff and wherever in the run: also in a square search. Not with a single upgrade
    (site `flip`)."""
    return [(json.loads(units), artifact, secs) for units, artifact, secs in db.execute(
        "SELECT b.units, b.artifact_id, avg(b.battle_secs) FROM sightings s JOIN runs r USING (run_id) JOIN battles b USING (battle_key) "
        "WHERE s.stage = ? AND s.site != 'flip' AND r.uid = ? AND b.uid = r.uid AND json_array_length(r.seed_list) >= ? "
        "AND json_extract(r.options, '$.what_if') IS NULL AND b.seed IN (SELECT value FROM json_each(r.seed_list)) "
        "GROUP BY s.run_id, b.units, b.artifact_id "
        "HAVING min(b.result IS 1) AND count(DISTINCT b.seed) = json_array_length(r.seed_list)", (str(stage), uid, seeds))]


def stage_winners(db, uid, stage, seeds, name):
    """{name(units, artifact): seconds} of `seed_winners`, the fastest of equal names; what gets the name None is left out."""
    found = {}
    for units, artifact, secs in seed_winners(db, uid, stage, seeds):
        i, secs = name(units, artifact), LIMIT_SECS if secs is None else secs
        if i is not None:
            found[i] = min(secs, found.get(i, secs))
    return found


def nearest_first(stages, winners, n_stages, most):
    """The names that `winners(stage)` -> {name: seconds} gives for `stages`, in that order of the stages, then the fastest: `most` at
    the most, of the first `n_stages` stages that have some."""
    ids = {}
    for s in stages:
        if not n_stages or len(ids) >= most:
            break
        secs = winners(s)
        n_stages -= bool(secs)
        ids.update(dict.fromkeys(sorted(secs, key=lambda i: (secs[i], i))))
    return list(ids)[:most]


def lower_formations(lua, rows, tpl, free, owned, pool, uid, seeds, season, fits=None, path=None):
    """({stage: [Candidate]}, {stage: how many were left out}) for the stages `rows` (OPT-82): the formations of `uid` that won every
    search seed (`seeds` at the least) on a lower stage of the same line and season (`season(stage)`), on the squares where they won,
    in the order of `nearest_first`. Left out: a hero not in `owned`, a square not in `free[stage]`, or other units than the team
    has on this stage with this account (subordinates, pets). Empty without a store, and beside one that only spools. The store
    is opened read-only. Adds the subordinates of their heroes to `tpl`, as `prepare` does.
    shortcut: they play with the template's artifact, not the one they won with; give `Candidate` an artifact when many lose by it."""
    base = history.history_dir(path, cli=True)
    db = base / "battles.db"
    if history._spool_only(base) or not db.is_file():
        return {}, {}
    out, left = {}, {}
    con = sqlite3.connect(f"file:{quote(str(db))}?mode=ro", uri=True, timeout=60)
    try:
        lines = {}
        for text, in con.execute("SELECT stages FROM runs WHERE uid = ?", (uid,)):
            lines.update((int(s), line) for s, line in json.loads(text or "{}").items())
        for stage, row in rows.items():
            tpl_, bad = (fits or {}).get(stage, tpl), set()

            def name(units, _):
                order, slots = (tuple(u[1] for u in units if u[0] == "hero"), tuple(u[2] for u in units))
                try:
                    if not set(order) <= set(owned) or len(order) > len(tpl_["hero_slots"]):
                        raise ValueError("not this account's team")
                    lineup.add_config_subs(tpl, lua, order)
                    subs = lineup.sub_tids(tpl_, order)
                    pets = lineup.team_pets(lua, order, row[1], subs) if tpl_["pet_start"] else ()
                    if [u[1] for u in units] != [*order, *subs, *pets]:
                        raise ValueError("other units")
                    lineup.check_slots(slots, free[stage], len(units))
                except ValueError:
                    bad.add((order, slots))
                    return None
                return Candidate(pool_order(order, pool), order, slots, tuple(pets), 1)
            below = (s for s in sorted(lines, reverse=True)
                     if s < stage and lines[s] == row[2] and season(s) == season(stage))
            out[stage] = nearest_first(below, lambda s: stage_winners(con, uid, s, seeds, name), LOWER_STAGES, LOWER)
            left[stage] = len(bad)
    except sqlite3.OperationalError as e:
        if "no such table" not in str(e):
            raise
        return {}, {}
    finally:
        con.close()
    return out, left


def lower_line(stage, i, n_seeds):
    """The line of a stage's `lower` in a result: counts only."""
    if not i["formations"]:
        return f"lower stages, stage {stage}: no formation to try ({i['left_out']} left out)"
    return (f"lower stages, stage {stage}: {i['tried']} of {i['formations']} formations played on the squares where they won "
            f"({i['left_out']} left out: a hero, unit or square that this account or stage lacks); {i['won']} wins all {n_seeds} seeds; "
            + (f"{i['unconfirmed']} won them too and did not hold on fresh ones; " if i.get("unconfirmed") else "") + f"{i['battles']} battles")


def merge(ex, play_slots, prog, scored, placed, ranked, rows, tpl, seeds, info, later=0, free=None, fits=None, site="record-team",
          first=None):
    """(placed2, ranked2, info2): the `scored` candidates merged into the placed rows `placed` [(stage, team, order,
    score, placements, slots, battles)] and the ranking `ranked` {stage: [(team, Score)]}.

    Per team the best candidate (the first of equals), by `lineup.worth` with the `lineup.Held` `first`: one that holds comes before a
    greater score. A regular row is replaced (order, score, slots) only by a better one; the team's candidates' placements and battles are added either way. A team without a row is
    appended after the others when its best candidate wins at least 1 seed, else counted `lost` (no row, no battle).
    An appended team that is not in `ranked` plays the template's squares (`lineup.default_slots`) on every seed (site
    and phase `site`) and joins the ranking: sorted, the existing rows first on ties. With `free`
    ({stage: squares}) the template's squares are checked against the stage first (`lineup.check_slots`, as
    `search_squares` does): a team whose default squares do not fit (a config subordinate may sit off the stage) plays
    its best candidate's own order and squares instead, and `info[stage]["ranking_own"]` counts those rows and
    `["own_teams"]` lists their teams (the keys exist only when there is one; `lineup.main` takes the list out before it
    saves `info`). `fits` {stage: template} replaces `tpl` for those stages (OPT-70).
    `info` is `score`'s. Inputs are not changed."""
    n = len(seeds)
    placed2 = list(placed)
    ranked2 = {s: list(r) for s, r in ranked.items()}
    info2 = copy.deepcopy(info)
    index = {(p[0], p[1]): j for j, p in enumerate(placed2)}
    unranked, own = {}, {}
    for stage, entries in scored.items():
        inf = info2[stage]
        teams = {}
        for e in entries:
            teams.setdefault(e[0].team, []).append(e)
        known = {t for t, _ in ranked2.get(stage, ())}
        for team, es in teams.items():
            b = es[0]
            for e in es[1:]:
                if lineup.worth(first, stage, e[0].order, *e[1:3]) > lineup.worth(first, stage, b[0].order, *b[1:3]):
                    b = e
            cand, slots, sc = b[:3]
            count, bat = sum(e[3] for e in es), sum(e[4] for e in es)
            j = index.get((stage, team))
            if j is None:
                if sc.wins < 1:
                    inf["lost"] += 1
                    continue
                index[(stage, team)] = len(placed2)
                placed2.append((stage, team, cand.order, sc, count, slots, bat))
                inf["new"] += 1
                inf["orders"].append(cand.order)
                if team not in known:
                    known.add(team)
                    unranked.setdefault(stage, []).append(team)
                    own[(stage, team)] = (cand.order, slots, len(cand.pets))
                continue
            _, _, order, score_, cnt, sl, battles = placed2[j]
            if lineup.worth(first, stage, cand.order, slots, sc) > lineup.worth(first, stage, order, sl, score_):
                order, score_, sl = cand.order, sc, slots
                inf["replaced"] += 1
                inf["orders"].append(order)
            else:
                inf["kept"] += 1
            placed2[j] = (stage, team, order, score_, cnt + count, sl, battles + bat)
    play, own_rows = {}, {}
    for s, ts in unranked.items():
        for t in ts:
            order, (own_order, own_slots, n_pets) = t, own[(s, t)]
            if free is None:
                sl = lineup.default_slots((fits or {}).get(s, tpl), t, n_pets)
            else:
                try:
                    sl = lineup.default_slots((fits or {}).get(s, tpl), t, n_pets)
                    lineup.check_slots(sl, free[s], len(lineup.team_units(tpl, t)))
                except ValueError:
                    order, sl = own_order, own_slots
                    own_rows.setdefault(s, []).append(t)
            play[(s, t)] = (order, sl)
    tasks = [(s, rows[s][0], rows[s][1], *play[(s, t)], seed, site)
             for s, ts in unranked.items() for t in ts for seed in seeds]
    if tasks:
        prog.phase(site, len(tasks), later, len(tasks))
        results = list(prog.over(ex.map(play_slots, tasks, chunksize=4)))
        k = 0
        for s, ts in unranked.items():
            new = []
            for t in ts:
                part = results[k:k + n]
                k += n  # keyed by the team, whichever order the battle played
                new.append(lineup._rank((r[0], t, r[3], r[4], r[5], r[6]) for r in part)[0])
            ranked2[s] = sorted(ranked2.get(s, []) + new, key=lambda x: x[1], reverse=True)
            info2[s]["ranking_rows"] = len(new)
            if s in own_rows:
                info2[s]["ranking_own"], info2[s]["own_teams"] = len(own_rows[s]), own_rows[s]
            info2[s]["battles"] += len(ts) * n
    return placed2, ranked2, info2


def summary_lines(info, n_seeds, seconds):
    """One line per stage of `info`, `records, stage S: ...`, counts only (no hero ids). A stage that was not played says
    a ranked team wins every seed (`needed`), or that it has no candidate."""
    out = []
    for stage, i in info.items():
        cases = ", ".join(f"{k} {v}" for k, v in sorted(i["cases"].items())) or "none"
        head = f"records, stage {stage}: {i['formations']} formations (cases {cases}); {i['candidates']} candidates; "
        if not i["played"]:
            out.append(head + ("not played, a team wins every seed" if i["candidates"] else "none played"))
            continue
        out.append(head + f"own squares: {i['won']} win at least 1 of {n_seeds} seeds, {i['won_all']} win all; "
                   f"searched {i['searched']} ({i['search_better']} better); placed: {i['new']} new, "
                   f"{i['replaced']} replaced, {i['kept']} kept, {i['lost']} lost; {i['ranking_rows']} ranking rows"
                   f"{', ' + str(i['ranking_own']) + ' on the record squares' if i.get('ranking_own') else ''}; "
                   f"{i['battles']} battles, {seconds:.0f}s")
    return out
