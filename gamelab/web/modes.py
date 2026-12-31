"""The saved game-mode results of `WORK/modes/<account>/*.json`, read at request time (WEB-12).

Why: a search for Dream Hunt, Dream Realm, Dura's Trials, Legend Trial or the Union Campaign writes one JSON file per run
to `WORK/modes/<account>/`. The `/modes` pages list them and draw the lineup to copy into the game. Nothing here is built
into the site cache: every request lists the folder and reads the files again, so a result a running search has just
saved shows on the next load. The module imports no lupa, PIL or protobuf and touches no database.

The shapes (READ IN CODE tools/modes.py `dream_hunt` doc, tools/lineup.py `stages` documents):
- A Dream Hunt file (`teams` list): `group` (the week's group), `std_level`, `teams` (per field: `artifact`, `heroes`, `squares`),
  `scores` (per field, per seed), `best_of` ({kills, cost_ms, points, seed}), `battles` (0 for a re-score), `validation`
  (a held-out run, or null), `start`, `final`. A file with only `teams` is a bare team list, of the mode its name begins with.
- A lineup file (`inputs` and `stages`): `inputs.battle.kind` names the mode (`dream-realm`, `dura`, `legend-trial`,
  `union-campaign`, `heroic-gauntlet`, `battle-drills`), `inputs.account.login_ms` the login whose roster it was played with, and each stage holds `ranking`,
  `placed` (order, `slots`, `pets`) and `artifacts`. A file saved since WEB-14 has `slots` and `pets` on its `ranking`
  rows too (the squares the team was played on before any placement) and, per stage, `start`: {`artifact`: [id, level] or
  null, `cells`: {square: [x, y]}} of the field. For an older file the side file of `tools.starts` holds the same
  (`derived_start`). The winning team of a stage is `gamelab.web.data.winners` (a pure
  copy of `tools.stage_pngs.winners`), as the stage pages read it.
- Slots: the first `len(heroes)` entries are the heroes' squares in order; the rest are the extra units of heroes that have
  them (subordinates, in hero order) and the pets (each pet carries its own slot). ASSUMED for the order of subordinates;
  `python -m tools.web check` counts how many files agree (`modes:` line).
- A Stellar Ascent file (OPT-60; READ IN CODE tools/raid.py `floor_doc`) is a lineup file of one floor with `inputs.raid`: `raid`,
  `date`, `phase`, `floor`, `squares` ({square: [x, y]} of the field) and `phase_floors` ([floor, enemy level, least level cut of
  the roster] per floor). The standard level changes every day, so a result is of its date alone: the date is in its `key`.
- A Primal Lord file (`mode` is `primal-lord`, OPT-59): `boss`, `boss_unit` (the boss's unit id, which the names table can
  name; absent in a file written before `tools.primal climb` saved it), `pool_share` (the share of its health the boss starts each
  battle with, 0 to 1), `hp_left`, `hp_max`, `attempts` (the tries of a day), `teams` (one team: `heroes`, `squares` for the
  heroes and their second units, `artifact`, `pets` as [[unit id, square], ...]), `damage` (per seed), `stats` ({`mean`, `best`,
  `expected_best`}: READ IN CODE tools/primal_starts.py `stats`), `battles`, `start` (the same four keys) and `validation`
  (null, or `best` and `start`, each with `damage` and `stats`).

"Best" (WEB-12): Dream Hunt ranks every team any file scored (the searched team and the start
team, whatever kind of run the file was) by (kills, then lower time) within one week's group, on the held-out numbers when
the team has them, else on its own; the same team in several files is one entry. Dream Realm ranks by damage within one boss
group and standard level; a tower floor by (wins, damage). A team with a hero the account does not own, or whose hire has
expired (`team_problems`), is never best; a lineup result played with an older login than another one for the same group
is not best either. They are listed under "other results" with the reason. Every file is read defensively: a half-written
or unreadable one is listed with its reason and never raises. Primal Lord (OPT-59) ranks by the typical best of the day's
tries (`stats.expected_best`; the mean of `damage` when the file has none) within one boss at one pool share, under the same
never-best rule. Heroic Gauntlet and Battle Drills (OPT-76) rank by the mean of `inputs.score` (kills, milliseconds survived,
else damage; it stands in the file's `damage`) within one battle group and standard level.
"""
import json
import math
import os
import re
from pathlib import Path

from gamelab.web import data

MODES = (("dream-hunt", "Dream Hunt"), ("dream-realm", "Dream Realm"), ("dura", "Dura's Trials"),
         ("legend-trial", "Legend Trial"), ("union-campaign", "Union Campaign"), ("primal-lord", "Primal Lord"),
         ("heroic-gauntlet", "Heroic Gauntlet"), ("battle-drills", "Battle Drills"),
         ("stellar-ascent", "Stellar Ascent"))
LABEL = dict(MODES)
TOWERS = ("dura", "legend-trial", "union-campaign", "stellar-ascent")
VALUED = ("dream-realm", "heroic-gauntlet", "battle-drills")  # lineup files ranked by one number, `inputs.score`, not by wins
ACCOUNT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
STEM = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,100}$")
MAX_BYTES = 16 * 1024 * 1024


BOUND = 1e30  # a number past this is not a result: it would overflow `float` in the short-number form


def num(v):
    """`v` when it is a finite int or float of at most `BOUND` in size (a bool is not one), else None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        return v if abs(v) <= BOUND and math.isfinite(v) else None
    except OverflowError:
        return None


def ints(v):
    """`v` as a list of ints (each at most 2**31 in size) when it is one (bool excluded), else None."""
    if not isinstance(v, list) or any(isinstance(x, bool) or not isinstance(x, int) or abs(x) > 2 ** 31 for x in v):
        return None
    return list(v)


def one_int(v):
    """`v` when it is a plain int of at most 2**31 in size (not a bool), else None."""
    return v if isinstance(v, int) and not isinstance(v, bool) and abs(v) <= 2 ** 31 else None


def registered(root):
    """The names of the account registry, `<name>.uid` in `keys/` beside `root` (gamelab/accounts.py: one file per account), or
    None without that folder. Names only: no key file is opened."""
    try:
        with os.scandir(Path(root).parent / "keys") as it:
            return {e.name[:-4] for e in it if e.name.endswith(".uid") and e.is_file(follow_symlinks=False)}
    except (OSError, TypeError):
        return None


def accounts(root):
    """Sorted account folder names under `root`: a folder with a safe name that is a registered account, so the folders of
    fetched streams (`state`) or of start teams are not listed. [] when `root` or the registry is missing."""
    names = registered(root)
    if not names:
        return []
    try:
        with os.scandir(root) as it:
            return sorted(e.name for e in it if ACCOUNT.match(e.name) and e.name in names and e.is_dir(follow_symlinks=False))
    except OSError:
        return []


def files(root, account):
    """Sorted `.json` file names of one account folder ([] for an unknown account): the only names a page may open."""
    if account not in accounts(root):
        return []
    try:
        with os.scandir(Path(root) / account) as it:
            return sorted(e.name for e in it if e.name.endswith(".json") and e.is_file(follow_symlinks=False))
    except OSError:
        return []


# ---- what a lineup result was played on (WEB-14)
STARTS_FILE, STARTS_VERSION = "mode_starts.json", 1  # `tools.starts` writes it to WORK/web (its FILE and VERSION)


def field_cells(v):
    """{square: (x, y)} of a saved `cells`, in square order; None when it is not one."""
    if not isinstance(v, dict) or not v or not all(isinstance(k, str) and k.isascii() and k.isdigit() and len(k) < 5 for k in v):
        return None
    out = {k: ints(c) for k, c in sorted(v.items(), key=lambda kv: int(kv[0]))}
    return {k: tuple(c) for k, c in out.items()} if all(c and len(c) == 2 for c in out.values()) else None


def start_of(doc):
    """{"cells": `field_cells`, "artifact": (id, level or None), (0, None) for no artifact, or None when `doc` does not say} of
    a stage's `start` or of an answer of `tools.starts`."""
    if not isinstance(doc, dict):
        return {}
    art = doc.get("artifact", False)
    if art is None:
        art = (0, None)
    else:
        ok = isinstance(art, list) and len(art) == 2 and one_int(art[0]) is not None
        art = (art[0], one_int(art[1])) if ok else None
    return {"cells": field_cells(doc.get("cells")), "artifact": art}


def read_starts(path):
    """The `files` of the side file `tools.starts` writes; {} when it is missing, half-written or of another version."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
        ok = doc["version"] == STARTS_VERSION and isinstance(doc["files"], dict)
        return doc["files"] if ok else {}
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return {}


def derived_start(files, res, team):
    """What the side file says of one team of `res`: `start_of`'s keys, `slots` and `pets` when they were derived, `why` when
    they were not. {} without an answer for the file as it is now (another `mtime_ns` is an answer of an older file)."""
    f = files.get(f"{res.get('account')}/{res.get('file')}")
    if not isinstance(f, dict) or f.get("mtime_ns") is None or f["mtime_ns"] != res.get("mtime_ns"):
        return {}
    a = (f.get("stages") or {}).get(str(team.get("stage"))) if isinstance(f.get("stages") or {}, dict) else None
    if not isinstance(a, dict):
        return {}
    out = start_of(a)
    if isinstance(a.get("why"), str):
        return dict(out, why=a["why"])
    row = a["teams"].get("-".join(map(str, team["heroes"]))) if isinstance(a.get("teams"), dict) else None
    if isinstance(row, dict) and ints(row.get("slots")) is not None and isinstance(row.get("pets"), list):
        out.update(slots=row["slots"], pets=_pet_rows(row["pets"]))
    return out


# ---- the crystal's square (OPT-76): in a battle of pattern Defend the engine puts the crystal on one of the player's squares,
# and the battle ends when a unit of that square dies (`tools.lineup.defend_squares`), so a result with a unit there is wrong
CRYSTAL_TEXT = "wrong: a hero stands on the crystal's square; do not use this formation"
SQUARES_TEXT = "squares not known, may be wrong"


def read_crystals(path):
    """{battle group, as text: square} of the side file `tools.starts` writes; {} when it does not have them."""
    try:
        got = json.loads(Path(path).read_text(encoding="utf-8"))["crystals"]
        return {g: q for g, q in got.items() if one_int(q) is not None}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return {}


def crystal_mark(crystals, group, slots, pet_squares=()):
    """What a saved team on battle group `group` is worth beside the crystal's square (`read_crystals`), for a tower, a stage or
    any other result: ("crystal", square) when a unit stands on it, ("squares", square) when `slots`, the squares of the
    team's units, is None (the file names none), else None. A group that is not of pattern Defend always gives None."""
    square = crystals.get(str(group))
    if square is None:
        return None
    if slots is None:
        return "squares", square
    return ("crystal", square) if square in (*slots, *pet_squares) else None


def mark_crystals(results, files, crystals):
    """Set `crystal` (`crystal_mark`) on every team of `results`; the squares are the file's, else those of `files`
    (`read_starts`)."""
    for res in results:
        for team in res["teams"] + [t for v in res["variants"] for t in v["teams"]]:
            slots, pets = team["slots"], team["pets"]
            if slots is None and str(team.get("group")) in crystals:
                side = derived_start(files, res, team)
                slots, pets = side.get("slots"), side.get("pets") or pets
            team["crystal"] = crystal_mark(crystals, team.get("group"), slots, [q for _tid, q in pets])
    return results


def crystal_problems(teams):
    """The marks of `mark_crystals` on `teams`, in the shape of `team_problem_list` (the number is the square)."""
    return [t["crystal"] for t in teams if t.get("crystal")]


def _pet_rows(pets):
    return [(p["tid"], p["slot"]) for p in pets if isinstance(p, dict)
            and one_int(p.get("tid")) is not None and one_int(p.get("slot")) is not None]


def _blank(account, file):
    stem = file[:-5]
    return {"account": account, "file": file, "name": stem if STEM.match(stem) else None, "mtime": None, "mtime_ns": None, "size": None,
            "error": None, "mode": None, "role": None, "key": None, "score": None, "score_text": "", "login_ms": None,
            "std_level": None, "group": None, "teams": [], "notes": [], "reason": None, "best": False, "variants": [],
            "problems": [], "problem_list": [], "why": None, "tech": [], "uid": None, "state": None, "score_plain": None, "seed_list": [],
            "full": False, "stop": None}


def read(root, account, file):
    """One result as a dict (`_blank`'s keys); `error` is set, and nothing else is trusted, for a file that cannot be used."""
    res = _blank(account, file)
    path = Path(root) / account / file
    try:
        st = path.stat()
        res["mtime"], res["mtime_ns"], res["size"] = st.st_mtime, st.st_mtime_ns, st.st_size
        if st.st_size > MAX_BYTES:
            res["error"] = f"file too large ({st.st_size} bytes)"
            return res
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except OSError as ex:
        res["error"] = f"cannot be read ({type(ex).__name__})"
        return res
    except ValueError as ex:  # JSONDecodeError and UnicodeDecodeError: a half-written file lands here
        res["error"] = f"not valid JSON, maybe still being written ({type(ex).__name__})"
        return res
    except (RecursionError, MemoryError, OverflowError) as ex:  # nested or sized past what the reader takes
        res["error"] = f"too deeply nested or too large to read ({type(ex).__name__})"
        return res
    if res["name"] is None:
        res["error"] = "the file name has characters this site does not serve"
        return res
    try:
        _shape(res, doc)
    except Exception as ex:  # a value of a kind this module did not expect (RecursionError, OverflowError too): say so
        res.update(error=f"unexpected content ({type(ex).__name__})", mode=None, teams=[], role=None, variants=[], notes=[])
    return res


def _shape(res, doc):
    if not isinstance(doc, dict):
        res["error"] = "not a JSON object"
    elif doc.get("mode") == "primal-lord":
        _lord(res, doc)
    elif isinstance(doc.get("stages"), dict) and isinstance(doc.get("inputs"), dict):
        _lineup(res, doc)
    elif isinstance(doc.get("teams"), list) and isinstance(doc.get("boss"), int) and not isinstance(doc.get("boss"), bool):
        _climb(res, doc)
    elif isinstance(doc.get("teams"), list) and "group" in doc:
        _hunt(res, doc)
    elif isinstance(doc.get("teams"), list):  # a start file holds teams alone: only its name says the mode
        mode = next((m for m in ("dream-hunt", "dream-realm", "primal-lord") if res["name"].startswith(m)), None)
        if mode is None:
            res["error"] = "a list of teams that does not say which mode it is for"
        else:
            _hunt(res, doc, mode)
    else:
        res["error"] = "unknown shape: no `teams` and no `inputs` with `stages`"


def damage_text(v):
    """A damage number in words a player reads: `300 billion`, `1.24 trillion`, `45 thousand`, `812`: three digits, never a long run."""
    v = num(v)
    if v is None:
        return "unknown"
    a = abs(v)
    for limit, word in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million"), (1e3, "thousand")):
        if a >= limit * 0.9995:  # what rounds to 1000 of a unit is 1 of the next
            x = v / limit
            digits = f"{x:.{0 if abs(x) >= 100 else 1 if abs(x) >= 10 else 2}f}"
            return (digits.rstrip("0").rstrip(".") if "." in digits else digits) + " " + word
    return f"{v:.0f}"


def battles_text(n, fresh=False, kind="best"):
    """`best of 10 fresh test battles`, `average of 1 test battle`: what a number was made from."""
    unit = ("fresh " if fresh else "") + ("test battle" if n == 1 else "test battles")
    return f"{kind} of {n} {unit}"


# ---- Dream Hunt
def _field_result(sc, idx):
    """The predicted result text of one field from its per-seed score list."""
    if isinstance(sc, dict):
        sc = [sc]
    if not isinstance(sc, list) or not sc or not all(isinstance(s, dict) for s in sc):
        return ""
    kills = [num(s.get("kills")) or 0 for s in sc]
    n_kill = sum(1 for k in kills if k >= 1)
    times = [s["cost_ms"] for s in sc if (num(s.get("kills")) or 0) >= 1 and num(s.get("cost_ms")) is not None]
    head = f"In the {len(sc)} test {'battle' if len(sc) == 1 else 'battles'} run while improving the team, this boss was "
    if not n_kill:
        return head + "never beaten"
    return head + f"beaten {n_kill} {'time' if n_kill == 1 else 'times'}" + (f", fastest {min(times) / 1000:.1f} s" if times else "")


def played(seeds, failed):
    """The number of seeds in `seeds` that are not in `failed` (a seed whose battles failed was not played)."""
    seeds = seeds if isinstance(seeds, list) else []
    failed = failed if isinstance(failed, list) else []
    return sum(1 for x in seeds if x not in failed)


def _numbers(best, n, fields, tries=None):
    """{"score", "short", "n"} from a `best_of` dict (kills and time: ranked by kills, then lower time), or None when it
    holds no usable kills and time. `fields` is the number of fields the kills are out of."""
    if isinstance(best, dict) and num(best.get("kills")) is not None and num(best.get("cost_ms")) is not None:
        return {"score": (best["kills"], -best["cost_ms"]), "n": n, "kind": "hunt", "tries": tries,
                "short": f"{best['kills']:g} of {fields} bosses beaten, {best['cost_ms'] / 1000:.1f} s in total"}
    return None


def value_text(v, score=None):
    """The mean value of a lineup file ranked by `score` (its `inputs.score`): kills, seconds or damage."""
    if score == "kills":
        return f"{v:.1f}".removesuffix(".0") + " kills"
    return f"{v / 1000:.1f} seconds survived" if score == "survival" else f"{damage_text(v)} damage"


def _damage_numbers(mean, n, score=None):
    """The same for a mean that ranks by itself: damage (Dream Realm), or what `score` names (`value_text`)."""
    return ({"score": (mean,), "n": n, "kind": "damage", "short": value_text(mean, score)}
            if num(mean) is not None else None)


def _variant(res, doc, which):
    """One team a Dream Hunt file scored: `which` is `teams` (the searched team) or `start` (the team it started from).
    None when the file holds no readable fields for it."""
    src = doc if which == "teams" else doc.get("start")
    if not isinstance(src, dict) or not isinstance(src.get("teams"), list):
        return None
    seeds = doc.get("seeds") if isinstance(doc.get("seeds"), list) else []
    best = src.get("best_of") if isinstance(src.get("best_of"), dict) else None
    idx = seeds.index(best.get("seed")) if best and best.get("seed") in seeds else None
    scores = src.get("scores")
    if not isinstance(scores, list):
        fin = doc.get("final") if isinstance(doc.get("final"), dict) else {}
        scores = fin.get("scores") if isinstance(fin.get("scores"), list) else []
    fields, notes = [], []
    for f, t in enumerate(src["teams"], 1):
        if not isinstance(t, dict) or ints(t.get("heroes")) is None:
            notes.append(f"Field {f} has no readable team.")
            continue
        fields.append({"title": f"Field {f}", "group": res["group"], "field": f, "heroes": ints(t["heroes"]), "slots": ints(t.get("squares")), "pets": [],
                       "artifact": one_int(t.get("artifact")),
                       "artifact_level": None, "template_artifact": False,
                       "result": _field_result(scores[f - 1] if f - 1 < len(scores) else None, idx)})
    if not fields:
        return None
    val = doc.get("validation") if isinstance(doc.get("validation"), dict) else None
    vpart = val.get("best" if which == "teams" else "start") if val else None
    vseeds = val.get("seeds") if val and isinstance(val.get("seeds"), list) else []
    tries = one_int(doc.get("attempts"))  # READ IN CODE tools/team_split.best_of_index: the median best of `attempts` tries
    tries = tries if tries and tries > 0 else None
    held = (_numbers(vpart.get("best_of"), played(vseeds, val.get("failed_seeds")), len(fields), tries)
            if isinstance(vpart, dict) else None)
    own = _numbers(best, played(seeds, doc.get("failed_seeds")), len(fields), tries)
    if res["mode"] != "dream-hunt":  # a bare list: the boss is not known, so it is no team of any battle
        return _finish(which, fields, notes, own, held, res["mode"], (res["mode"], None, None), "boss not known")
    return _finish(which, fields, notes, own, held, "dream-hunt", (res["group"], res["std_level"]),
                   f"week group {res['group']}, standard level {res['std_level']}")


def _finish(which, fields, notes, own, held, mode, gkey, gtext):
    sig = (mode, gkey) + tuple((t["artifact"], tuple(t["heroes"]), tuple(t["slots"] or ())) for t in fields)
    return {"which": which, "label": "searched team" if which == "teams" else "start team", "teams": fields, "notes": notes,
            "own": own, "held": held, "sig": sig, "mode": mode, "gkey": gkey, "gtext": gtext}


def _climb(res, doc):
    """A Dream Realm climb file (`boss`, `teams`, `damage` per seed, `start`, `validation` with means): the searched team and
    the start team, each with the mean damage over its seeds (the held-out mean when the file validated it)."""
    res["mode"] = "dream-realm"
    std = num(doc.get("std_level"))
    res["std_level"] = int(std) if std else None
    boss = one_int(doc["boss"])
    if boss is None:
        res["error"] = "the boss id is not a usable number"
        return
    res["group"], res["stop"] = boss, doc.get("stop")
    val = doc.get("validation") if isinstance(doc.get("validation"), dict) else None
    vn = played(val.get("seeds"), val.get("failed_seeds")) if val else 0
    out = []
    for which, src in (("teams", doc), ("start", doc.get("start"))):
        if not isinstance(src, dict) or not isinstance(src.get("teams"), list):
            continue
        fields = []
        for f, t in enumerate(src["teams"], 1):
            if isinstance(t, dict) and ints(t.get("heroes")) is not None:
                fields.append({"title": f"Boss {boss}", "stage": boss, "group": boss, "heroes": ints(t["heroes"]), "slots": ints(t.get("squares")),
                               "pets": [], "artifact": one_int(t.get("artifact")),
                               "artifact_level": None, "template_artifact": False, "result": ""})
        dmg = src.get("damage")
        vals = [d for d in dmg if num(d) is not None] if isinstance(dmg, list) else []
        own = _damage_numbers(sum(vals) / len(vals), len(vals)) if vals else None
        vpart = val.get("best" if which == "teams" else "start") if val else None
        held = _damage_numbers(vpart.get("mean"), vn) if isinstance(vpart, dict) and vn else None
        for t in fields:
            t["result"] = (own or held or {"short": ""})["short"]
        if fields:
            out.append(_finish(which, fields, [], own, held, "dream-realm", dream_key(boss, res["std_level"]),
                               dream_text(boss, res["std_level"])))
    res["variants"] = out
    if not out:
        res["error"] = "no team with a readable hero list"
        return
    res["teams"], res["notes"] = out[0]["teams"], []
    res["role"] = "search" if (num(doc.get("battles")) or 0) > 0 else ("validation" if val else "start")


def _lord_numbers(part, tries):
    """{"score", "short", "n", "tries"} of one team of a Primal Lord file from `part` (`damage` per battle and `stats`), or
    None when it holds no usable damage. The number is `stats.expected_best` (the typical best of `tries` tries) when the
    file has one and `tries` is above 1, else the mean of `damage`; `n` is the number of battles."""
    dmg = part.get("damage") if isinstance(part, dict) else None
    vals = [d for d in dmg if num(d) is not None] if isinstance(dmg, list) else []
    if not vals:
        return None
    mean = sum(vals) / len(vals)
    stats = part.get("stats") if isinstance(part.get("stats"), dict) else {}
    best = num(stats.get("expected_best"))
    if best is None or not tries:
        return dict(_damage_numbers(mean, len(vals)), tries=None)
    return {"score": (best,), "n": len(vals), "kind": "lord", "tries": tries,
            "short": f"{damage_text(best)} damage as the typical best of {tries} tries (average {damage_text(mean)}, "
                     f"best test battle {damage_text(max(vals))})"}


def _lord(res, doc):
    """A Primal Lord file (`mode` `primal-lord`: `boss`, `pool_share`, `attempts`, `teams`, `damage` per seed, `stats`,
    `start`, `validation` with `best` and `start`): the searched team and the start team, each with the typical best of the
    day's tries (the held-out one when the file validated it). A pet's square follows the team's squares in `slots`, so two
    placements of the pet are two teams. One boss at one pool share is one group: a boss with less health left is another battle."""
    res["mode"] = "primal-lord"
    boss = one_int(doc.get("boss"))
    if boss is None:
        res["error"] = "the boss id is not a usable number"
        return
    res["group"], res["stop"] = boss, doc.get("stop")
    res["login_ms"] = int(doc["login_ms"]) if num(doc.get("login_ms")) is not None else None
    share = num(doc.get("pool_share"))
    share = round(share, 3) if share is not None and 0 <= share <= 1 else None
    gtext = f"boss {boss} at {share * 100:g}% of its health" if share is not None else f"boss {boss}"
    hp_left, hp_max = num(doc.get("hp_left")), num(doc.get("hp_max"))  # above 2**31: not through `one_int`
    res["tech"].append(gtext + (f" ({hp_left} of {hp_max})" if hp_left is not None and hp_max is not None else ""))
    unit = one_int(doc.get("boss_unit"))  # the pages name the boss from it; a file without the key has no name
    unit = unit if unit and unit > 0 else None
    if unit:
        res["tech"].append(f"boss {boss} is unit {unit}")
    tries = one_int(doc.get("attempts"))
    tries = tries if tries and tries > 1 else None
    val = doc.get("validation") if isinstance(doc.get("validation"), dict) else None
    out = []
    for which, src in (("teams", doc), ("start", doc.get("start"))):
        if not isinstance(src, dict) or not isinstance(src.get("teams"), list):
            continue
        fields = []
        for t in src["teams"]:
            if not isinstance(t, dict) or ints(t.get("heroes")) is None:
                continue
            squares = ints(t.get("squares"))
            pets = [(p[0], p[1]) for p in (t["pets"] if isinstance(t.get("pets"), list) else [])
                    if isinstance(p, list) and len(p) == 2 and one_int(p[0]) is not None and one_int(p[1]) is not None]
            fields.append({"title": f"Boss {boss}", "stage": boss, "group": one_int(doc.get("group")), "boss_unit": unit, "heroes": ints(t["heroes"]),
                           "slots": squares + [s for _, s in pets] if squares is not None else None, "pets": pets,
                           "artifact": one_int(t.get("artifact")), "artifact_level": None, "template_artifact": False, "result": ""})
        own = _lord_numbers(src, tries)
        held = _lord_numbers(val.get("best" if which == "teams" else "start"), tries) if val else None
        for t in fields:
            t["result"] = (own or held or {"short": ""})["short"]
        if fields:
            out.append(_finish(which, fields, [], own, held, "primal-lord", ("primal-lord", boss, share), gtext))
    res["variants"] = out
    if not out:
        res["error"] = "no team with a readable hero list"
        return
    res["teams"], res["notes"] = out[0]["teams"], []
    res["role"] = "search" if (num(doc.get("battles")) or 0) > 0 else ("validation" if val else "start")


def dream_key(boss, std):
    """One Dream Realm boss at one standard level is one group, whatever kind of file scored a team for it."""
    return ("dream-realm", boss, std)


def dream_text(boss, std):
    return f"boss {boss}, standard level {std}"


def _hunt(res, doc, mode="dream-hunt"):
    """A Dream Hunt file, or a bare list of teams of `mode`."""
    res["mode"] = mode
    group, std = one_int(doc.get("group")), num(doc.get("std_level"))
    res["group"] = group
    res["std_level"] = int(std) if std is not None else None
    res["variants"] = [v for v in (_variant(res, doc, "teams"), _variant(res, doc, "start")) if v]
    if not res["variants"]:
        res["error"] = "no field with a readable hero list"
        return
    first = res["variants"][0]
    res["teams"], res["notes"] = first["teams"], list(first["notes"])
    battles = num(doc.get("battles"))
    if first["own"] is None and first["held"] is None:
        res["role"] = "teams"
    elif battles and battles > 0:
        res["role"] = "search"
    elif isinstance(doc.get("validation"), dict):
        res["role"] = "validation"
    else:
        res["role"] = "start"
    res["stop"] = doc.get("stop")
    if doc.get("stop") == "interrupted":
        res["notes"].append("The run was stopped early: this is the best team it had found.")


# ---- lineup files (Dream Realm, the towers)
def full_search(inputs, stage):
    """Whether a lineup file's stage was searched in full: the standard or thorough effort, every team of a pool with a choice
    played once in the first pass (battles that failed in the host do not count), and the squares searched unless a team won
    without that. A replay of one carried team is not. shortcut: a square search that ran into its own limit is not told apart."""
    try:
        pool, size, first = {x for x in str(inputs.get("pool") or "").split(",") if x}, inputs["size"], stage["phase1"]
        return (inputs["effort"] in ("standard", "thorough") and not inputs.get("what_if") and len(pool) > size
                and first["battles"] - first["host_errors"] >= math.comb(len(pool), size)
                and bool(stage["placed"] or stage["place_skipped"]))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def _raid_of(res, inputs):
    """`inputs.raid` of a Stellar Ascent file as {`raid`, `date`, `phase`, `floor`, `place` (in words), `squares`, `cuts` {floor: least
    level cut}}, also kept in `res["raid"]`; None when it is not one."""
    doc = inputs.get("raid")
    if not isinstance(doc, dict) or not isinstance(doc.get("date"), str) or any(one_int(doc.get(k)) is None for k in ("raid", "phase", "floor")):
        return None
    rows = doc.get("phase_floors") if isinstance(doc.get("phase_floors"), list) else []
    out = {k: doc[k] for k in ("raid", "date", "phase", "floor")}
    out.update(squares=doc.get("squares"), place=f"raid {doc['raid']}, phase {doc['phase']}, floor {doc['floor']}",
               cuts={r[0]: r[2] for r in rows if isinstance(r, list) and len(r) == 3 and one_int(r[0]) is not None and num(r[2]) is not None})
    res["raid"] = out
    return out


def made_with(inputs):
    """(account, login, state, template, pack) a file of `tools.lineup` was played with, or None when it does not name them all. The
    login is in it because the state leaves the heroes' levels out (READ IN CODE: tools.lineup `account_state`)."""
    acct = inputs.get("account") if isinstance(inputs.get("account"), dict) else {}
    out = acct.get("uid"), acct.get("login_ms"), acct.get("state"), inputs.get("template_hash"), inputs.get("pack_hash")
    return out if all(isinstance(x, (int, str)) and x for x in out) and not (inputs.get("what_if") or inputs.get("tool")) else None


def later_checks(results, folder):
    """Count a tower result by the later check of its team: a file `tools.lineup --team --slots --flip --json` wrote to `folder`
    plays the team as it is (`flip.<stage>.base`) on `--flip-seeds` battles. It must be the same stage, heroes and squares in
    order, login, account state, template and pack, on more battles than the result's own. The file names no pet or artifact: both
    come from the template (READ IN CODE: tools.lineup `run_flips`), so a result with an artifact of its own is left alone. Nor does it name the mode, the
    standard level, `--ults` or `--score`, so a check played with other ones is not told apart (ASSUMED: checks use the defaults)."""
    want = {}
    for r in results:
        if r["mode"] in TOWERS and r.get("made") and len(r["teams"]) == 1 and r["teams"][0]["template_artifact"]:
            want.setdefault((r["made"], r["teams"][0]["stage"]), []).append(r)
    for path in sorted(Path(folder).glob("*.json")) if want else ():
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            for sid, f in (doc.get("flip") or {}).items():
                wins, n, damage = f["base"]["wins"], f["seeds"], f["base"]["damage"]
                for res in want.get((made_with(doc["inputs"]), int(sid)), ()):  # two files may hold the same team
                    t = res["teams"][0]
                    if [t["heroes"], t["slots"]] == [f["team"], f["slots"]] and n > t["seeds"] and 0 <= wins <= n:
                        _count(res, wins, n, damage)
                        t.update(wins=wins, seeds=n, damage=damage, plain=res["score_plain"], result=res["score_text"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            continue  # another kind of file, or a half-written one
    return results


def _count(res, wins, seeds, damage):
    """The score of a tower or Union Campaign result: `rank` is what `classify` ranks by (files hold 3 battles, or 13 for a checked team)."""
    mean = damage / seeds
    res.update(score=(wins, mean), rank=(wins / seeds, seeds, mean), score_plain=f"won {wins:g} of {seeds:g} test battles",
               score_text=f"won {wins:g} of {seeds:g} test battles, {damage_text(mean)} damage on average")


def _lineup(res, doc):
    inputs = doc["inputs"]
    battle = inputs.get("battle") if isinstance(inputs.get("battle"), dict) else {}
    kind = battle.get("kind")
    if kind not in LABEL or kind in ("dream-hunt", "primal-lord"):
        res["error"] = f"unknown mode {kind!r}" if isinstance(kind, str) else "no battle kind in `inputs.battle`"
        return
    res["mode"] = kind
    score = inputs.get("score") if inputs.get("score") in ("kills", "survival") else None
    std = num(battle.get("std_level"))
    res["std_level"] = int(std) if std else None
    acct = inputs.get("account") if isinstance(inputs.get("account"), dict) else {}
    res["login_ms"] = int(acct["login_ms"]) if num(acct.get("login_ms")) is not None else None
    sl = inputs.get("seed_list")
    res["seed_list"] = [x for x in sl if isinstance(x, int) and not isinstance(x, bool) and abs(x) < 2 ** 63][:64] if isinstance(sl, list) else []
    res["uid"] = one_int(acct.get("uid"))  # the history store's key of the account (never shown)
    res["state"] = acct["state"] if isinstance(acct.get("state"), str) and len(acct["state"]) < 64 else None
    raid = _raid_of(res, inputs) if kind == "stellar-ascent" else None
    if kind == "stellar-ascent" and raid is None:
        res["error"] = "no readable `inputs.raid`"
        return
    res["made"] = made_with(inputs)
    pets_rule = inputs.get("pets") is True  # READ IN CODE tools/lineup.py `_play`: the rule adds the camp pet and its subordinate
    ids, wins, damage, seeds, stage_teams = [], 0, 0, 0, []
    for sid in sorted(doc["stages"], key=lambda s: (0, int(s)) if str(s).isdigit() and len(str(s)) < 12 else (1, str(s))):
        sdoc = doc["stages"][sid]
        try:
            cands = data.winners(sdoc, 0)
            cands = [w for w in cands if num(w["damage"]) is not None and num(w["wins"]) is not None
                     and num(w["seeds"]) is not None and w["seeds"] > 0]
        except Exception:  # a stage document of a shape this module does not know
            cands = []
        if not cands:
            res["tech"].append(f"stage {sid} has no result")
            continue
        if kind in VALUED:
            cands.sort(key=lambda w: -w["damage"])
        w = cands[0]
        heroes, slots = ints(w["order"]), ints(w["slots"]) if w["slots"] is not None else None
        pets = _pet_rows(w.get("pets") or [])
        if heroes is None:
            res["tech"].append(f"stage {sid} has no readable hero list")
            continue
        ids.append(str(sid))
        wins, damage, seeds = wins + w["wins"], damage + w["damage"], seeds + w["seeds"]
        title = {"dream-realm": "Boss", "dura": "Floor", "legend-trial": "Floor", "union-campaign": "Stage",
                 "stellar-ascent": "Floor"}.get(kind, "Group") + f" {sid}"
        if kind in TOWERS:
            m = re.search(r"-t(\d+)-f(\d+)$", res["name"] or "")
            if m:
                title += f" (tower {m.group(1)}, floor {m.group(2)} by the file name)"
        mean = w["damage"] / w["seeds"]
        won = f"won {w['wins']:g} of {w['seeds']:g} test battles"
        words = f"{won}, {value_text(mean, score)} on average"
        if inputs.get("score") in ("damage", "kills", "survival"):  # every played battle counts as a win there
            words = won = f"{value_text(mean, score)} on average of {w['seeds']:g} test battles"
        unsure = any(p.get("sure") is False and p.get("order") == w["order"] for p in sdoc.get("placed") or ())  # `tools.floor_teams` says so
        stage_teams.append((sid, {"title": title, "heroes": heroes, "slots": slots, "pets": pets, "artifact": w["artifact"],
                                  "artifact_level": w["level"], "template_artifact": w["artifact"] is None,
                                  "pets_rule": pets_rule and not pets, "start": start_of({"cells": raid["squares"]} if raid else sdoc.get("start")),
                                  **({"place": raid["place"]} if raid else {}), **({"sure": False} if unsure else {}),
                                  "result": words,
                                  "stage": int(sid) if str(sid).isdigit() and len(str(sid)) < 12 else None,
                                  "group": one_int(sdoc.get("group")), "rule": one_int(sdoc.get("rule")),
                                  "wins": w["wins"], "seeds": w["seeds"], "plain": won,
                                  "damage": w["damage"]}, w))
    res["teams"] = [t for _, t, _ in stage_teams]
    # a raid file searched a part of the roster (`tools.raid search --pool-size`), so it proves no floor impossible
    res["full"] = not raid and all(full_search(inputs, sdoc) for sdoc in doc["stages"].values())
    if not res["teams"]:
        res["role"] = "empty"
        return
    res["role"] = "result"
    res["group"] = ", ".join(ids)
    if kind in VALUED:  # a boss is one group whatever the file: these join the entries of the climb files
        res["variants"] = []
        for sid, team, w in stage_teams:
            boss = int(sid) if str(sid).isdigit() and len(str(sid)) < 12 else None
            if boss is None:
                res["tech"].append(f"stage {sid} is not a boss id")
                continue
            own = _damage_numbers(w["damage"] / w["seeds"], int(w["seeds"]), score)
            key, text = dream_key(boss, res["std_level"]), dream_text(boss, res["std_level"])
            if kind != "dream-realm":  # kills, seconds and damage are never held against each other
                key, text = (score or "damage", boss, res["std_level"]), f"group {boss}, standard level {res['std_level']}"
            v = _finish("teams", [team], [], own, None, kind, key, text)
            v["wins"] = w["wins"]
            res["variants"].append(v)
        res["role"] = "search"
        return
    res["key"] = (kind, tuple(ids), raid["date"] if raid else None)
    _count(res, wins, seeds, damage)  # the towers and the Union Campaign are won by speed: `score_plain` has no damage
    if res["tech"]:
        res["notes"].append("Some stages of this file could not be used (see Details).")


# ---- the roster: who the account owns, who it only hired
HIRE_DAY_SECONDS = 86400


def read_roster(root, account):
    """The roster file `tools.web roster --acct NAME` wrote (`<modes>/state/roster-<account>.json`: `heroes` ids, `hired`
    {hero id: start ts in seconds}, `hire_days`, `login_ms`), as {"heroes": set, "hired": {int: int}, "hire_days": int|None,
    "login_ms", "source"}; None when the file is missing or unusable."""
    try:
        with open(Path(root) / "state" / f"roster-{account}.json", encoding="utf-8") as f:
            doc = json.load(f)
        heroes = ints(doc["heroes"])
        hired = {int(k): int(v) for k, v in (doc.get("hired") or {}).items()}
        days = doc.get("hire_days")
        prog = {}
        for kind, rows in (doc.get("progress") or {}).items():  # finished floors per tower, as `tools.web roster` read them
            if kind == "legend-trial" and isinstance(rows, dict) and isinstance(rows.get("levels"), dict) and num(rows.get("season")):
                prog[kind] = {"season": int(rows["season"]),
                              "levels": {str(k): int(v) for k, v in rows["levels"].items() if num(v) and 0 <= v < 100000}}
            elif kind == "dura" and isinstance(rows, dict):
                prog[kind] = {"levels": {str(k): int(v) for k, v in rows.items() if num(v) and 0 <= v < 100000}}
        return {"progress": prog, "heroes": set(heroes), "hired": hired, "hire_days": int(days) if num(days) else None,
                "login_ms": doc.get("login_ms") if num(doc.get("login_ms")) else None,
                "source": "the roster file of the newest login"}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def team_problem_list(heroes, roster, now):
    """`team_problems` as [(kind, hero id)], kind `expired` (a hired hero whose hire ended) or `missing` (not on the roster)."""
    if roster is None:
        return []
    out = []
    for h in sorted(set(heroes)):
        if h in roster["hired"]:
            days = roster["hire_days"]
            if days is None or roster["hired"][h] + days * HIRE_DAY_SECONDS < now:
                out.append(("expired", h))
        elif h not in roster["heroes"]:
            out.append(("missing", h))
    return out


def team_problems(heroes, roster, now):
    """Why a team of `heroes` cannot be played by the account, as texts; [] when it can, or when there is no roster to
    check against. The hire rule is the client's (READ IN CODE, as `tools.accounts.expired_hires`:
    `ed.HeroRentData.IsExpired`, hu_game_common1.lua): a hero in
    `voidRent.heroes` is usable until `ts + RentDurationDays * 86400 < now`, and with the length unknown every hire counts
    as expired (ASSUMED). A hired hero is hired even when the roster lists it."""
    return [f"hero {h} is hired and the hire has expired" if kind == "expired" else f"hero {h} is not on the account's roster"
            for kind, h in team_problem_list(heroes, roster, now)]


# ---- best and other
def _set_problems(obj, teams, heroes, roster, now):
    """`problems` and `problem_list` of a result or an entry: why its teams cannot be used, the crystal's square first."""
    marks = crystal_problems(teams)
    obj["problems"] = [{"crystal": CRYSTAL_TEXT, "squares": SQUARES_TEXT}[kind] for kind, _ in marks] + team_problems(heroes, roster, now)
    obj["problem_list"] = marks + team_problem_list(heroes, roster, now)


def _basis_text(e):
    """What the entry's number was made from, in words a player reads."""
    n, kind = e["basis_n"], ("average" if e["mode"] in VALUED else "best")
    tries = (e["held"] if e["basis"] == "held" else e["own"] or {}).get("tries") if e["mode"] not in VALUED else None
    if tries and tries > 1:  # a Dream Hunt or Primal Lord number is the typical best of `tries` tries, measured over `n` test battles
        unit = ("fresh " if e["basis"] == "held" else "") + ("test battle" if n == 1 else "test battles")
        said = "" if e["mode"] == "primal-lord" else f"typical best of {tries} tries, "  # the number itself says so there
        return f"{said}measured over {n} {unit}" + ("" if e["basis"] == "held" else ", not yet checked on fresh ones")
    if e["mode"] == "primal-lord":  # a file with no typical best of several tries: its number is the mean of its battles
        kind = "average"
    if e["basis"] == "held":
        return battles_text(n, True, kind)
    return battles_text(n, False, kind) + ", not yet checked on fresh ones"


def _hunt_entries(results, roster, now):
    """One entry per distinct team set (mode, group, and each field's artifact, heroes and squares) over every file that
    scored a Dream Hunt or Dream Realm team, whatever kind of run the file was. Its numbers are the held-out ones (a
    validation on other seeds) when any file has them for this team (the one with most seeds), else the file's own; `basis`
    says which. Within a group an entry with held-out numbers ranks above any entry without (the two sets of seeds are not
    comparable); each set ranks on its own numbers (kills then lower time; damage), and a login's time and then the file's
    time break an exact tie (a later login only has stronger heroes, so it never ranks by itself). The best entry is the
    first of that order whose team the account can play. An entry without held-out numbers that looks better on the search
    seeds than the best says so."""
    by_sig = {}
    for r in results:
        if r["error"]:
            continue
        for v in r["variants"]:
            e = by_sig.setdefault(v["sig"], {"sig": v["sig"], "mode": v["mode"], "group": v["gtext"], "std_level": r["std_level"],
                                             "sources": [], "own": None, "held": None, "variant": None})
            e["sources"].append((r["file"], v["which"], r["role"]))
            for kind in ("own", "held"):
                n = v[kind]
                if n is not None and (e[kind] is None or (n["n"], r["mtime"] or 0) > (e[kind]["n"], e[kind]["mtime"])):
                    e[kind] = dict(n, file=r["file"], which=v["which"], mtime=r["mtime"] or 0, variant=v, res=r)
            if e["variant"] is None:
                e["variant"], e["res"] = v, r
    entries = []
    for e in by_sig.values():
        src = e["held"] or e["own"]
        e["basis"] = "held" if e["held"] else ("own" if e["own"] else None)
        if src:
            e.update(basis_n=src["n"], score=src["score"], source=(src["file"], src["which"]), mtime=src["mtime"],
                     variant=src["variant"], res=src["res"])
            e["score_text"] = f"{src['short']} ({_basis_text(e)})"
        else:
            e.update(score=None, score_text="", source=(e["res"]["file"], e["variant"]["which"]), mtime=e["res"]["mtime"] or 0,
                     basis_n=0)
        e["login"] = e["res"]["login_ms"] or 0
        e["group_key"] = (e["mode"], e["variant"]["gkey"])
        heroes_of = [h for f in e["sig"][2:] for h in f[1]]
        _set_problems(e, e["variant"]["teams"], heroes_of, roster, now)
        e["best"], e["reason"], e["why"] = False, None, None
        entries.append(e)
    by_group = {}
    for e in entries:
        if e["score"] is None:
            e["reason"], e["why"] = "no result saved for this team", ("noscore",)
        elif e["problems"]:
            e["reason"], e["why"] = "never best: " + "; ".join(e["problems"]), ("problems",)
        else:
            by_group.setdefault(e["group_key"], []).append(e)
    for rows in by_group.values():
        win = max(rows, key=lambda e: (e["basis"] == "held", e["score"], e["login"], e["mtime"]))
        win["best"] = True
        for e in rows:
            if e is win:
                continue
            e["reason"], e["why"] = f"beaten by the team of {win['source'][0]}", ("beaten",)
            if e["basis"] == "own" and win["basis"] == "held":
                e["reason"], e["why"] = f"not checked on other seeds yet; the best one was ({win['source'][0]})", ("unchecked", False)
                if win["own"] is not None and e["own"]["score"] > win["own"]["score"]:
                    e["reason"] += ": it looks better on the search seeds, so check it on other seeds"
                    e["why"] = ("unchecked", True)
    entries.sort(key=lambda e: -e["mtime"])
    return entries


def classify(results, roster=None, now=0):
    """Mark `best` on the best result of each group in place, and set `reason` on every other one; returns the entries
    (`_hunt_entries`: Dream Hunt and Dream Realm teams, one group per week or per boss and standard level). A tower floor
    is the group of its lineup files: ranked by (share of the test battles won, their number, mean damage per seed), then the
    later login, then the file's time, and skipped as best when its team has a hero the account cannot play (`team_problems`)."""
    entries = _hunt_entries(results, roster, now)
    groups = {}
    for r in results:
        if r["error"]:
            r["reason"], r["why"] = r["error"], ("error",)
        elif r["variants"]:
            r["reason"] = None
        elif r["role"] == "result":
            heroes_of = [h for t in r["teams"] for h in t["heroes"]]
            _set_problems(r, r["teams"], heroes_of, roster, now)
            if r["problems"]:
                r["reason"], r["why"] = "never best: " + "; ".join(r["problems"]), ("problems",)
            else:
                groups.setdefault(r["key"], []).append(r)
        else:
            r["reason"], r["why"] = "no stage in it has a result", ("nostage",)
    for rows in groups.values():
        win = max(rows, key=lambda r: (r["rank"], r["login_ms"] or 0, r["mtime"] or 0))
        win["best"] = True
        for r in rows:
            if r is not win:
                r["reason"], r["why"] = f"beaten by {win['file']} for the same group", ("beaten",)
    return entries


def stale(res, newest_login):
    """True when a lineup result was played with a login older than the account's newest one (Dream Hunt plays standard levels)."""
    return (res["mode"] not in (None, "dream-hunt") and res["login_ms"] is not None and newest_login is not None
            and res["login_ms"] < newest_login)


def read_all(root, account):
    """Every file of one account folder, read now (not yet classified), its teams held against the crystals' squares."""
    side = Path(root).parent / "web" / STARTS_FILE
    results = later_checks([read(root, account, f) for f in files(root, account)], Path(root).parent / "lineup")
    return mark_crystals(results, read_starts(side), read_crystals(side))


def load_account(root, account, roster=None, now=0):
    """(results, entries) of one account folder, read now."""
    results = read_all(root, account)
    return results, classify(results, roster, now)


def newest_result_login(results):
    """The newest login time (ms) the account's own files name, or None."""
    logins = [r["login_ms"] for r in results if r["login_ms"] is not None]
    return max(logins) if logins else None
