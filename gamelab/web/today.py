"""The day sheet of an account joined to its saved teams, and the page `/today` that shows it (SRV-19).

Why: `python -m tools.today sheet` resolves which boss, week and floors a day has, and `gamelab.web.modes` ranks every
team that was saved for one. Neither says "this is the team for today". `join` lays one on the other by the read model's
own group keys, so a team is only ever named for the very battle it was tested on: the same boss at another standard
level is another battle.

The sheet holds ids only and the results folder is read at the time of the join, so a result that has just been saved
counts at once. No lupa, no `tools`, nothing computed about the game.

A row (made by `tools/today_sheet.py`): `mode`, `date` and either the key of its battle (`dream-realm`: `boss`,
`std_level`; `dream-hunt`: `group`, `std_level`; `dura`: `floors` as [[floor, battle group], ...], which begin after
the floors of `sweep`, [first, last] or None: those need no battle) or `why`, the reason it was not
resolved, with `step`, the part that refused (`NOT_KNOWN`), and `closed` for a mode that is not open. `legend-trial` is a row of
floors per open tower, `stellar-ascent` the floors of the open raid's phase; its results count for their own date only. A Dream Realm row may have `next`, the battle of the level above, which a kill opens.

`primal-lord` has the `boss` and its `boss_unit`; a team tested at any share of its health is one for it.

`stage-line` is a line of stages: `first` (the stage ID of its number 1), `done` and `cap` as for a tower.

**The state of a row** (`_settle_floors`, `_settle_battle`; `tally` counts them): a row is one target.
- **The newest login** here and below is any login since which nothing changed that the team takes into a battle (`current`): its heroes, its
  artifact and the player-wide parts. The sheet's `roster` holds since when each is as it is (`tools.today_roster.since`). What a search did
  not find is a word on every hero, so it holds only while none changed (`unchanged`).
- `ready`: a playable team tested with the newest login, for each open floor one that won every test battle (`SURE` or more), for
  each boss one whose search ended by itself. `done` (no floor left, or by `target_state` no attempt left) and `sweep` (no battle needed) count with it.
- `unfinished`: the search ended on its limit of battles or before this floor, or it was no full one (`modes.full_search`).
- `blocked`: a full search with the newest login found no sure team for the first floor without one.
- `stale`: the team that is shown was not tested with the newest login, or its file names none. Dream Hunt has standard levels: never.
- `missing`: no team, or none the account can play. `unresolved`: the target is not known. A closed mode is no target.

**Progress the maintainer states** (`python -m tools.today at`, `NAME-progress.json`): the sheet holds it when it was made later. A
newer and higher one takes the passed floors off the page at once (`pass_floors`); a lower one needs a new sheet.

The page (`today_doc`): one document of plain data, in which a time is in seconds, a state is one of the words above and nothing is escaped.
`webui/src/pages/Today.jsx` draws it; this module writes no markup.
- **When there is a sheet.** `app.today_root` is set (`tools.web serve` sets it), `NAME-sheet.json` is one `check_doc` passes
  and it is the site's account's. Else the page holds only the command that makes one, and stderr gets one line with the
  reason. The same when the file cannot be drawn. A row that cannot be drawn is left out, and that line counts it;
  any other broken key costs its own part only, and that line names it. Without `next_daily` the reset is at 00:00 UTC.
- **Today is the UTC date of the request**, and the sheet has rows per date. A sheet without that date is old: the
  rows of the last day before today stand there instead, else those of its first day.
- **One line on age** (`_freshness`, DESIGN.md section 8) names the login and at most one reason why the page may be off; its fold names every
  source and every reason (`reasons`): no row for today, a login from before the last daily reset (00:00 UTC; the counts are what the reset refills), a newer login than the sheet's as
  `/upgrades` finds it, rows that cannot be drawn. A count whose own reset has passed since the sheet was made is not shown.
- **Only a count that was `seen` is exact**, and only when the sheet is of today and of the newest login; else it is "at most". One in the state `refilled` was full at its reset and nothing is known since, so
  the page says "up to" and why. A card whose target was read before the newest login says when; what is older than the last
  reset only, that line says once.
- **A team is judged on the day it is for**: as of that day's 00:00 UTC, or now when that is later, so a hire that ends
  tonight does not put a team under Tomorrow. A floor has a team from one won battle on, Dream Hunt from one beaten boss on.
- **Words** are those a player knows, as on `/modes`: the names come from the cache, and every id, file name and standard
  level is in the closed Details fold. A text with a Chinese character is never shown.
- **A team tested at another standard level only** is shown as that, never as the best team for the battle.
- "Upgrades" is the head of `/upgrades`: its first steps, or none when the plan is not to be followed (`NO_FOLLOW`).
- The cards stand in the order of `KNOWN`, whatever their state. A command is in the closed Details fold only.
- The live page refreshes itself (`static/live.js`). Nothing in the document changes from one minute to the next, so the page is only
  drawn anew when a fact has changed; `static/reset.js` counts down in the reader's browser.
- **On a hosted copy** (`pages.hosted`) the days are named by their dates and an age is a date: the copy is read on a later day too.
"""
import datetime
import hashlib
import json
import re
import sys
from pathlib import Path

from gamelab.learn import budget
from gamelab.names import CJK
from gamelab.web import art, data, levels, modes, modes_pages, pages, upgrades

TITLE = "Today"
DAY = 86400
LABEL = {**modes.LABEL, "stage-line": "Stages"}
AHEAD = 10  # ASSUMED: a line is ready when so many stages from the position have a sure team
FLOOR_MODES = ("dura", "legend-trial", "stellar-ascent")
SURE = 3  # a sure floor team won every one of at least so many battles, as `tools.modes legend-trial --report` counts
READY, DONE, SWEEP, UNFINISHED, BLOCKED, STALE, MISSING, UNRESOLVED = (
    "ready", "done", "sweep", "unfinished", "blocked", "stale", "missing", "unresolved")
NEEDS_NOTHING = (READY, DONE, SWEEP)  # what the count of ready targets counts
# the other states, in the order they are told in, with the words of `tools.today sheet`; the page's are in webui/src/parts/State.jsx
OPEN_STATES = {STALE: "from an older login", UNFINISHED: "not finished", BLOCKED: "blocked", MISSING: "none yet",
               UNRESOLVED: "not worked out"}
NEW, OLD, UNKNOWN = "new", "old", "unknown"  # the login of a result against the newest one
FETCH = re.compile(r"(?:^|/)fetch-(\d{8}T\d{6})Z$")
NOT_COVERED = ("the other open modes",)  # no rows of the sheet, so not in the count that `tools.today sheet` prints
LOGIN_LAG = 120 * 1000  # ASSUMED: a fetch session logs in at most so many ms after the time in its folder's name
UNSAVED = ("unsaved", "no saved team")
REFILLED = "refilled at the reset, not seen since"


def group_key(row):
    """The key of `gamelab.web.modes.classify` for a row that is one battle: an entry's `group_key`."""
    if row["mode"] == "dream-realm":
        return row["mode"], modes.dream_key(row["boss"], row["std_level"])
    if row["mode"] == "primal-lord":  # what its health left is changes hourly, so a team of any share of it is one for the boss
        return row["mode"], (row["mode"], row["boss"])
    return row["mode"], (row["group"], row["std_level"])


def floor_key(mode, group, date=None):
    """The same for a floor: the `key` of a result file that holds this one battle group. A Stellar Ascent result is of its `date`."""
    return mode, (str(group),), date if mode == "stellar-ascent" else None


def _same(row, entries):
    """The entries of the row's battle."""
    key = group_key(row)
    return [x for x in entries if x["group_key"] == key or row["mode"] == "primal-lord" and (x["mode"], x["group_key"][1][:2]) == key]


UNPLAYABLE = ("crystal", "squares", "expired", "missing")  # the codes of `_unplayable`; a reason with one of them has the team as its third item


def _unplayable(problems):
    """(code, text) for saved teams that must not be used; `problems` are the `problem_list`s of `gamelab.web.modes.classify` of them."""
    kinds = {kind for rows in problems for kind, _number in rows}
    if "crystal" in kinds:
        return "crystal", modes.CRYSTAL_TEXT
    if "squares" in kinds:
        return "squares", modes.SQUARES_TEXT
    if "expired" in kinds:
        return "expired", "the saved team has a hired hero whose hire has expired"
    return "missing", "the saved team has a hero the account does not own"


def _team(file, which, text, fields, res, ended=False):
    """`ended`: a search from or to this team ended by itself, not on its limit of battles."""
    return {"file": file, "name": res["name"], "which": which, "text": text, "fields": fields, "login_ms": res["login_ms"],
            "result": res, "ended": ended}


def current(login_ms, heroes, artifact, since):
    """Whether what a battle of this team reads of the account is still as it was at the login of `login_ms`; `since` is `since_block`'s.
    A hero or an artifact that the newest login lacks makes it old. `artifact` 0 is none; with None the file does not say which one it
    was, so none of them may have changed."""
    need = [since["common"], *(since["heroes"].get(str(h)) for h in heroes)]
    need += since["artifacts"].values() if artifact is None else [since["artifacts"].get(str(artifact))] if artifact else []
    return login_ms is not None and None not in need and login_ms >= max(need)


def unchanged(login_ms, newest, since=None):
    """Whether nothing that any battle reads has changed since that login: what a search over the whole roster did not find holds only then."""
    return login_ms is not None and (login_ms >= newest or since is not None and login_ms >= max(_times(since)))


def _times(since):
    return [since["common"], *since["heroes"].values(), *since["artifacts"].values()]


def since_block(doc, newest=0):
    """The `since` of the sheet's `roster` (`tools.today_roster.since`), or None: it cannot be read, or a result is of a login after the
    sheet's (`newest`, ms), of which the sheet cannot say what it changed."""
    try:
        since = doc["roster"]["since"]
        good = all(type(ms) is int for ms in _times(since)) and newest // 1000 <= doc["newest_login"]
        return since if good else None
    except (KeyError, TypeError, AttributeError):
        return None


def age(res, newest, since=None, teams=None):
    """`NEW` when a result was made with the `newest` login (ms), or when nothing its `teams` (default: the result's own) take into a battle has
    changed since its login (`current`; without `since` that is not known). One that names no login is old when its file is older than
    that login, and unknown otherwise: the file's time is no login."""
    if res["login_ms"] is not None:
        teams = teams or res.get("teams")
        same = since is not None and teams and all(current(res["login_ms"], t["heroes"], t["artifact"], since) for t in teams)
        return NEW if res["login_ms"] >= newest or same else OLD
    return OLD if (res["mtime"] or 0) * 1000 < newest else UNKNOWN


def _ended(entry, results):
    """Whether a search that this entry's team came out of ended by itself."""
    files = {file for file, which, _role in entry["sources"] if which == "teams"}
    return any(r["file"] in files and (r["stop"] == "local optimum" or r["full"]) for r in results)


def _runner_logins(root, name):
    """{run: login (ms)} of the daily runner's ledger (`scripts/daily.py`), of the runs whose log named it, which is
    what `checked` says: a run that died or was not fetched has an outcome too, but nobody read its log."""
    try:
        runs = json.loads((Path(root).parent / "today" / f"{name}-ledger.json").read_text(encoding="utf-8"))["runs"]
        return {r["name"]: r["login_ms"] for r in runs if type(r["login_ms"]) is int and r.get("checked") is True}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return {}


def read_results(root, name, login, since=None):
    """(`gamelab.web.modes.read_all`'s results, the newest login in ms): the later of the sheet's `login` (seconds) and the
    files'. A climb file names no login; it gets the one of the run on the second machine that wrote it, when that is on record: the
    ledger's of the daily runner, else the first known login after the time in the name of the fetch folder that the run was given. The
    times of `since` (`since_block`) are known logins too."""
    results = modes.read_all(root, name)
    newest = max(login * 1000, modes.newest_result_login(results) or 0)
    lacking = {f"modes/{name}/{r['file']}": r for r in results if not r["error"] and r["login_ms"] is None}
    runs = _runner_logins(root, name) if lacking else {}
    known = {login * 1000, newest, *runs.values(), *(_times(since) if since else ())}
    for folder in sorted((Path(root).parent / "pc-runs").glob("*/live.json")) if lacking else ():
        try:
            live = json.loads(folder.read_text(encoding="utf-8"))
            wrote = {"/".join(k.split("/")[-3:]): sha for part in ("files", "same", "fetched") for k, sha in live.get(part, {}).items()}
            mine = {k: sha for k, sha in wrote.items() if k in lacking}
            if not mine:
                continue
            at = runs.get(folder.parent.name)
            if at is None:
                ticket = json.loads(folder.with_name("ticket.json").read_text(encoding="utf-8"))
                at = max(int(datetime.datetime.strptime(m[1] + "+0000", "%Y%m%dT%H%M%S%z").timestamp()) * 1000
                         for m in map(FETCH.search, ticket["arguments"]) if m)
                first = min((x for x in known if 0 <= x - at <= LOGIN_LAG), default=at)
                at = max((x for x in known if x // 1000 == first // 1000), default=at)  # one of them may be known to the second only
            for key, sha in mine.items():
                if hashlib.sha256((Path(root).parent / key).read_bytes()).hexdigest() == sha:
                    lacking[key]["login_ms"] = at
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
            continue  # a record of another shape says nothing
    return results, max(newest, modes.newest_result_login(results) or 0)  # a climb's run may have had a login newer than every other


def _lord_best(same, newest, since=None):
    """The best playable team of a Primal Lord over every share of its health: one of the `newest` login goes first."""
    return max((x for x in same if x["score"] and not x["problems"]), default=None,
               key=lambda x: (age(x["res"], newest, since, x["variant"]["teams"]) == NEW, x["score"], x["login"], x["mtime"]))


def line_tries(entries, crystals=()):
    """{stage ID: [{`login_ms`, `file` (also as `name`), `team` (the heroes of a winning team or None), its `artifact`, `text`, `wins`, `seeds`, `mark`, `full`}]} of the
    account's stage results (`gamelab.web.data.saved_entries`): one per winning team, best first, or one without a team. A what-if run is none.
    `mark` is `gamelab.web.modes.crystal_mark` by `crystals` (`read_crystals`)."""
    out = {}
    for x in entries:
        inputs = x["inputs"] if isinstance(x["inputs"], dict) else {}
        if inputs.get("what_if") or not isinstance(x["stage"], int):
            continue
        try:
            won = [(list(w["order"]), w["artifact"], w["wins"] or 0, w["seeds"] or 0, modes.crystal_mark(dict(crystals), x["doc"].get("group"), w["slots"], [q for _tid, q in modes._pet_rows(w.get("pets") or [])]))
                   for w in data.winners(x["doc"], 1)]
        except (KeyError, TypeError, AttributeError):
            continue
        account = inputs.get("account") if isinstance(inputs.get("account"), dict) else {}
        ms = modes.num(account.get("login_ms"))
        full, part = modes.full_search(inputs, x["doc"]), budget.played(x["doc"].get("searched"))
        out.setdefault(x["stage"], []).extend({
            "login_ms": ms and int(ms), "file": x["file"], "name": x["file"], "team": team, "artifact": artifact, "wins": wins, "seeds": seeds, "mark": mark, "full": full,
            "text": "" if not team else f"won {wins} of {seeds} test battles" + (f", {part}" if part else "") if seeds else "test battles not recorded"}
            for team, artifact, wins, seeds, mark in won or [(None, None, 0, 0, None)])
    return out


def _sure_try(r):
    return bool(r["seeds"]) and r["wins"] >= r["seeds"] >= SURE


def _stage_team(rows, newest, roster=None, when=0, since=None):
    """{`team` (the best try with a team that can be used at `when`, or None), `new` (one was made with the newest login), `lost` (that login found
    none, so the team is older), `sure`, `age`, `wrong` (without a team: the best try that must not be used, or None) and `why` (its
    `_unplayable`)} of a stage's tries: a team of the newest login goes first, then a sure one. A try counts as of the newest login by
    `current` for its team, one without a team by `unchanged`."""
    def rank(r):
        return _sure_try(r), r["wins"] / (r["seeds"] or 1), r["login_ms"] or 0, r["file"]
    def is_new(r):
        return bool(r["login_ms"]) and (unchanged(r["login_ms"], newest, since) or since is not None and bool(r["team"])
                                        and current(r["login_ms"], r["team"], r["artifact"], since))
    new, teams = [r for r in rows if is_new(r)], [r for r in rows if r["team"]]
    problems = [([r["mark"]] if r.get("mark") else []) + modes.team_problem_list(r["team"], roster, when) for r in teams]
    good = [r for r, bad in zip(teams, problems) if not bad]
    won = [r for r in good if any(r is x for x in new)]
    best = max(won or good, default=None, key=rank)
    wrong = max(zip(teams, problems), default=None, key=lambda x: rank(x[0])) if best is None else None
    return {"team": best, "wrong": wrong and wrong[0], "why": wrong and _unplayable([wrong[1]]),
            "new": bool(new), "lost": bool(new) and not any(r["team"] for r in new), "sure": best is not None and _sure_try(best),
            "age": None if best is None else NEW if won else OLD if best["login_ms"] else UNKNOWN, "tried": bool(rows), "full": any(r["full"] for r in new)}


def _settle_line(row, tries, newest, roster=None, when=0, since=None):
    """Set the `state` of a stage line, its `team` for the next stage, `ahead` ([(stage number, `_stage_team`)] of the next `AHEAD` stages),
    `walk` (how many stages from the position on have a winning team without a gap, the newest login's loss being one) and `end`, the
    (number, `_stage_team`) of the stage that ends it. The first of `ahead` without a sure team of the newest login decides the state."""
    if row["done"] >= row["cap"]:
        row["state"] = DONE
        return
    row.update(ahead=[], walk=0, end=None)
    for number in range(row["done"] + 1, row["cap"] + 1):
        got = _stage_team(tries.get(row["first"] + number - 1, []), newest, roster, when, since)
        if len(row["ahead"]) < AHEAD:
            row["ahead"].append((number, got))
        if row["end"] is None and (got["team"] is None or got["lost"]):
            row["end"] = number, got
        elif row["end"] is None:
            row["walk"] += 1
        if row["end"] and len(row["ahead"]) == AHEAD:
            break
    first = row["ahead"][0][1]
    row["team"], row["none"] = first["team"], None if first["team"] else first["why"] or (("nowin", "no winning team found yet") if first["tried"] else UNSAVED)
    number, got = next(((n, g) for n, g in row["ahead"] if g["lost"] or not g["sure"] or g["age"] != NEW), (None, None))
    if got is None:
        row["state"] = READY
        return
    row["stop"] = {"floor": number}
    if got["wrong"] and number == row["done"] + 1:
        row["state"] = MISSING
    elif got["new"]:
        row["state"] = BLOCKED if got["lost"] and got["full"] else UNFINISHED
    elif got["sure"]:
        row["state"] = STALE
    else:
        row["state"] = UNFINISHED if got["team"] or number > row["done"] + 1 else MISSING


def _entry_team(x, results):
    """`_team` of an entry."""
    file, which = x["source"]
    share = x["group_key"][1][2] if x["mode"] == "primal-lord" else None
    text = x["score_text"] + (f", with the boss at {share * 100:.0f}% of its health" if share is not None else "")
    return _team(file, which, text, x["variant"]["teams"], x["res"], _ended(x, results))


def entry_for(row, entries, results=(), newest=0, since=None):
    """(the best playable entry of the row's battle or None, (code, text) of why there is none, with the team for `UNPLAYABLE`). `results`: the files, which
    say whether its search ended."""
    key, same = group_key(row), _same(row, entries)
    best = _lord_best(same, newest, since) if row["mode"] == "primal-lord" else next((x for x in same if x["best"]), None)
    if row["mode"] == "dream-hunt" and any(x["score"] for x in same):  # a team counts from one beaten boss on
        def rank(x):  # the order of `gamelab.web.modes._hunt_entries`
            return x["basis"] == "held", x["score"], x["login"], x["mtime"]
        won = [x for x in same if x["score"] and x["score"][0] >= 1]
        same = won or same
        if not won:
            near = max((x for x in same if x["score"]), key=rank)
            return None, ("nokill", f"no team with a kill yet (closest try: {near['score_text']}, {near['res']['name']})")
        best = max((x for x in won if not x["problems"]), key=rank, default=None)
    if best is not None:
        return _entry_team(best, results), None
    wrong = max((x for x in same if x["problems"]), key=lambda x: (bool(x["score"]), x["score"] or (), x["login"], x["mtime"]), default=None)
    if wrong is not None:
        return None, (*_unplayable([wrong["problem_list"]]), _entry_team(wrong, results))
    if same:
        return None, ("noscore", "a saved team without a result")
    if row["mode"] == "primal-lord":
        return None, UNSAVED
    battle, _std = key[1][-2:]
    others = {x["group_key"][1][-1] for x in entries if x["mode"] == row["mode"] and x["group_key"][1][-2] == battle}
    if others:
        return None, ("level", f"saved at another standard level only ({len(others)})")
    return None, UNSAVED


def other_level(row, entries, results=(), newest=0, since=None):
    """Of the teams `entry_for` gives for the row's battle at each other standard level the one saved last, or None."""
    battle = group_key(row)[1][-2]
    stds = {x["group_key"][1][-1]: None for x in entries if x["mode"] == row["mode"] and x["group_key"][1][-2] == battle}
    teams = [entry_for({**row, "std_level": std}, entries, results, newest, since)[0] for std in stds]
    return max((t for t in teams if t), key=lambda t: t["result"]["mtime"] or 0, default=None)


def _seeds(res):
    return sum(t["seeds"] for t in res["teams"])


def _is_sure(res):
    """Whether a floor's result can be played and won every battle, at least `SURE` of them, and its file does not call the team
    not sure (`tools.floor_teams` asks for fresh battles too)."""
    return not res["problems"] and all(t.get("sure") is not False for t in res["teams"]) and res["score"][0] >= _seeds(res) >= SURE


def fresh_team(row, entries, results, newest, since=None):
    """The best playable team of the row's battle that was tested with the newest login, or None."""
    same = [x for x in _same(row, entries) if x["score"] and not x["problems"] and age(x["res"], newest, since, x["variant"]["teams"]) == NEW]
    x = max(same, key=lambda x: (x["basis"] == "held", x["score"], x["mtime"]), default=None)
    return x and _team(*x["source"], x["score_text"], x["variant"]["teams"], x["res"], _ended(x, results))


def floor_for(mode, group, results, newest=0, date=None, since=None):
    """`entry_for` for one floor, over the result files. A sure team goes before one that won more of more battles, and of
    the sure teams one of the `newest` login (ms) goes first."""
    same = [r for r in results if r["key"] == floor_key(mode, group, date)]
    won = [r for r in same if r["score"][0] >= 1]
    best = next((r for r in won if r["best"]), None)
    best = best and max(filter(_is_sure, won), default=best,
                        key=lambda r: (age(r, newest, since) == NEW, r["score"], r["login_ms"] or 0, r["mtime"] or 0))
    if best is not None:
        return _team(best["file"], "teams", best["score_plain"], best["teams"], best), None
    if won:
        wrong = max(won, key=lambda r: (r["score"], r["login_ms"] or 0, r["mtime"] or 0))
        return None, (*_unplayable([wrong["problem_list"]]), _team(wrong["file"], "teams", wrong["score_plain"], wrong["teams"], wrong))
    if same:
        near = max(same, key=lambda r: r["score"])
        return None, ("nowin", f"no winning team yet (closest try: {near['score_plain']}, {near['name']})")
    return None, UNSAVED


def floors_text(first, last):
    return f"floor {first}" if first == last else f"floors {first} to {last}"


def old_source(row, now, login):
    """Whether the row was read from a reply older than the last daily reset before `now` or than the newest `login` (seconds).
    Never for Dream Hunt: its week follows from the schedule."""
    return bool(row.get("source_ms")) and row["mode"] != "dream-hunt" and row["source_ms"] // 1000 < max(now // DAY * DAY, login)


def newest_progress(found):
    """The newest of `found` [(ms, source, floor)], at equal times the higher floor; None when there is none."""
    return max(found, key=lambda x: (x[0], x[2]), default=None)


def read_progress(root, name):
    """({unit: (ms, floor, season)}, why) of the floors that were stated with `tools.today at`; `why` is "" unless the file is
    there and cannot be used, and then nothing of it is. The floors of another `season` are other floors."""
    try:
        with open(Path(root) / f"{name}-progress.json", encoding="utf-8") as f:
            doc = json.load(f)
        units = {str(k): (v["ms"], v["floor"], v["season"]) for k, v in doc["units"].items()}
        if doc["version"] != 1 or any(type(n) is not int or n < 0 for v in units.values() for n in v):
            raise ValueError
        return units, ""
    except FileNotFoundError:
        return {}, ""
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as err:
        return {}, f"the file of stated floors cannot be read ({type(err).__name__})"


def pass_floors(row, stated):
    """`row` without the floors that a newer and higher stated floor has passed."""
    if row.get("unit") not in stated:
        return row
    ms, floor, season = stated[row["unit"]]
    if season != row.get("season") or ms <= row["source_ms"] or floor < row["done"]:
        return row
    swept, row = row.get("sweep"), {**row, "done": floor, "source": "stated", "source_ms": ms}
    if "floors" not in row:
        return row
    return {**row, "floors": [f for f in row["floors"] if f[0] > floor],
            "sweep": [max(swept[0], floor + 1), swept[1]] if swept and swept[1] > floor else None}


def _cut_floors(row, results, newest, since=None):
    """The floors of a Stellar Ascent row on which the level rule leaves no team of the account any damage, by its files of that day and of the
    `newest` login: levels go up, so a file from before any change (`unchanged`) says nothing."""
    if row["mode"] != "stellar-ascent":
        return set()
    cuts = [r["raid"]["cuts"] for r in results if r.get("raid") and not r["error"] and unchanged(r["login_ms"], newest, since)
            and (r["raid"]["raid"], r["raid"]["phase"], r["raid"]["date"]) == (row["raid"], row["phase"], row["date"])]
    return {f for f, _group in row["floors"] if cuts and all(c.get(f, 0) >= 1 for c in cuts)}


def _settle_floors(row, results, newest, since=None):
    """(state, the floor that stops it or None): {`floor`, `tried` (the closest try's text or None), its `wins`, `new` (tried with the
    newest login, or `unchanged` since), `none` (the `NO_TEAM` code of a team that cannot be played, or None), `age` (of a sure team that is not new)}."""
    if not row["floors"]:
        return SWEEP if row.get("sweep") else DONE, None
    for floor, group, team, why in row["teams"]:
        stop = {"floor": floor, "tried": None, "wins": 0, "new": False, "none": None, "age": None}
        if team is not None and _is_sure(team["result"]):
            stop["age"] = age(team["result"], newest, since)
            if stop["age"] != NEW:
                return STALE, stop
            continue
        if why and why[0] == "cut":
            return BLOCKED, {**stop, "new": True, "cut": True}
        tries = [r for r in results if r["key"] == floor_key(row["mode"], group, row["date"]) and _seeds(r) and not r["problems"]]
        new = [r for r in tries if age(r, newest, since) == NEW]
        whole = [r for r in new if unchanged(r["login_ms"], newest, since)]  # another hero may have grown since the others
        near = max(new or tries, key=lambda r: r["score"][0] / _seeds(r), default=None)
        if near:
            stop.update(tried=near["score_plain"], wins=near["score"][0], new=near in whole)
        elif why and why[0] in UNPLAYABLE:  # a team that won, but not one to play
            stop["none"] = why[0]
            return MISSING, stop
        if any(r["full"] and _seeds(r) >= SURE for r in whole):
            return BLOCKED, stop
        return UNFINISHED if new or floor != row["teams"][0][0] else MISSING, stop  # it went on from the floors below
    return READY, None


def _settle_battle(battle, mode, entries, results, newest, since=None):
    """Set the `state`, the `age` and the `fresh` team of a row, or of its `next`, that is one battle with its team."""
    team = battle["team"]
    battle.update(age=None, fresh=None)
    if team is None:
        battle["state"] = MISSING
        return
    if mode != "dream-hunt":  # it is played at a standard level: `gamelab.web.modes.stale`
        battle["age"] = age(team["result"], newest, since, team["fields"])
        if battle["age"] != NEW:
            battle["state"], battle["fresh"] = STALE, fresh_team({**battle, "mode": mode}, entries, results, newest, since)
            return
    battle["state"] = READY if team["ended"] else UNFINISHED


def target_state(row, counted=True):
    """The state of a joined row as a target of the day (DESIGN.md, "When a target is Done"): `DONE` when the sheet states that no attempt is left,
    whatever the team. `counted`: the reset that refills the attempts has not passed yet. A refilled count says nothing of what was used since."""
    left = row.get("attempts")
    if row["state"] and counted and isinstance(left, dict) and left.get("state") in ("seen", "at most") and type(left.get("left")) is int and left["left"] == 0:
        return DONE
    return row["state"]


def shown_state(row, state):
    """The state a page shows of a target: floors to sweep stand before "No team yet", which means that nothing can be played."""
    return SWEEP if state == MISSING and row.get("sweep") else state


def tally(rows, counted=True):
    """(ready targets, open targets, {state: its rows}) of joined rows by the state a page shows; the states are `OPEN_STATES`, only those there are."""
    states = [(s, r) for r in rows if (s := shown_state(r, target_state(r, counted)))]
    return (sum(s in NEEDS_NOTHING for s, _r in states), len(states),
            {s: got for s in OPEN_STATES if (got := [r for x, r in states if x == s])})


def join(rows, results, roster, now, newest=0, stated=(), tries=(), since=None):
    """`results` are `gamelab.web.modes.read_all`'s, not classified: each date's rows are joined to the teams that can be
    played on that day, as of its 00:00 UTC or `now` when that is later. Per row of the sheet a copy with `team` (or None) and `none`, the (code, text) of why there is none. A row whose
    teams are of another standard level only also gets `near`, `other_level`'s. A row of floors
    gets `teams`: [(floor, battle group, team or None, why)], and its `team` is that of the first floor, the one to
    play next. A row that is not resolved, or has no open floor, has neither a team nor a reason. `state` is that of the module text,
    for the `newest` login (ms, `read_results`); `tries` is `line_tries`'s for the stage lines, `since` `since_block`'s. The state is None for a closed mode; `stop` the floor that stops a tower."""
    out, days = [], {}
    for date in {r["date"]: None for r in rows}:
        start = datetime.datetime.fromisoformat(date).replace(tzinfo=datetime.timezone.utc).timestamp()
        mine = [dict(r) for r in results]  # classify marks them in place
        days[date] = mine, modes.classify(mine, roster, max(now, start)), max(now, start)
    for row in rows:
        row = {**pass_floors(row, dict(stated)), "team": None, "none": None, "state": None, "stop": None, "near": None}
        if row.get("next"):
            row["next"] = dict(row["next"])
        results, entries, when = days[row["date"]]
        if "why" in row:
            row["state"] = None if row.get("closed") else UNRESOLVED
        elif row["mode"] == "stage-line":
            _settle_line(row, dict(tries), newest, roster, when, since)
        else:
            if row["mode"] in FLOOR_MODES:
                row["teams"] = [(floor, group, *floor_for(row["mode"], group, results, newest, row["date"], since)) for floor, group in row["floors"]]
                cut = _cut_floors(row, results, newest, since)
                row["teams"] = [(*t[:3], ("cut", "no damage possible under the level rule")) if t[3] == UNSAVED and t[0] in cut else t for t in row["teams"]]
                if row["teams"]:
                    row["team"], row["none"] = row["teams"][0][2:]
                row["state"], row["stop"] = _settle_floors(row, results, newest, since)
            else:
                battles = [row] + ([row["next"]] if row.get("next") else [])
                for b in battles:
                    b["team"], b["none"] = entry_for({**row, **b}, entries, results, newest, since)
                    b["near"] = other_level({**row, **b}, entries, results, newest, since) if b["none"] and b["none"][0] == "level" else None
                    _settle_battle(b, row["mode"], entries, results, newest, since)
                states = [b["state"] for b in battles]
                row["now"] = row["state"]  # of the battle itself; `state` is that of the target, with the level above
                row["state"] = next((s for s in (MISSING, STALE, UNFINISHED) if s in states), READY)
        out.append(row)
    return out


# ---- the sheet file
MAX_AHEAD = 100_000  # stages of one line; the longest has a few thousand
VERSION = 2  # 2: with `roster`. An older one is drawn, with a note, until the site has made a new one (`gamelab/web/refresh.py`)
KNOWN = ("stage-line", *FLOOR_MODES, "dream-realm", "dream-hunt", "primal-lord")  # in the order of the cards, which is that of Home's panel


def check_doc(doc, name):
    """The sheet `doc` of the account `name`; ValueError when it is not one. What is broken in it, the page says part by part."""
    if not isinstance(doc, dict) or doc.get("version") not in range(1, VERSION + 1):
        raise ValueError(f"not a sheet of version {VERSION} or older")
    if doc.get("account") != name:
        raise ValueError("another account's sheet")
    return doc


def load(root, name):
    """(sheet, None) of `<root>/<name>-sheet.json`, or (None, why there is none)."""
    if root is None:
        return None, "no folder of day sheets is set"
    if not modes.ACCOUNT.match(str(name or "")):
        return None, "the site has no account name"
    try:
        with open(Path(root) / f"{name}-sheet.json", encoding="utf-8") as f:
            doc = check_doc(json.load(f), name)
        return doc, None
    except FileNotFoundError:
        return None, "no sheet file"
    except (OSError, ValueError, RecursionError) as err:  # ValueError: not JSON, not UTF-8, or refused by check_doc
        known = type(err) is ValueError  # the text of check_doc; another error may quote the file
        return None, str(err) if known else f"a file that cannot be read ({type(err).__name__})"


# ---- words
# what the page says for a row that is not resolved, by the part that refused; its own text is in Details
NOT_KNOWN = {"panel": "Your saved sessions do not hold this mode's screen yet, so the boss is not known.",
             "calendar": "The boss calendar in your saved sessions does not hold this day.",
             "season": "Your saved sessions do not say when the season began, so the strength of the boss is not known.",
             "standard": "The game does not show the strength of the boss for this day.",
             "days": "The game's text does not say on which days this tower is open.",
             "line": "Your login does not list these stages, so your place in them is not known.",
             "boss": "More than one boss is open, and the files do not say which one is yours.",
             "raid": "The game's files do not say which floors are open on this day.",
             "progress": "Your saved sessions do not say how far you are in this tower."}
NO_TEAM = {"unsaved": "No saved team yet.",
           "level": "No saved team yet at this strength. The saved teams for this boss were tested at another one.",
           "expired": "The saved team has a hired hero whose hire has run out.",
           "missing": "The saved team has a hero that is not on your roster.",
           "crystal": "The saved team stands on the crystal's square, so its result is wrong. Do not use it; it has to be run again.",
           "squares": "The squares of the saved team are not known, and one square of this battle is the crystal's, so its result may be wrong.",
           "noscore": "A team is saved, but without a result.",
           "nowin": "No winning team yet.",
           "cut": "No team of yours can do damage here: the enemy's level is too far above yours.",
           "nokill": "No team with a kill yet."}
SOURCE = {"stage-line": "Your progress", "primal-lord": "This boss", "dream-realm": "This boss", "dura": "Your progress", "legend-trial": "Your progress", "stellar-ascent": "Your progress"}  # what a card's reply told
PLACE = ("login", "panel", "stated")  # who told a tower's finished floor: the login, the tower's screen, the maintainer
# the row of scripts/pc.py that searches a team for the mode
PC_ROWS = {"dream-realm": "tools.modes dream-realm", "dura": "tools.modes dura", "legend-trial": "tools.modes legend-trial",
           "stellar-ascent": "tools.raid search"}
ENDS = ("closes", "expires", "season ends", "phase ends")  # the kinds of `tools/almanac_rows.py` that are an end
_IDS = re.compile(r" \((?:id|item) [0-9, ]+\)| - (?:parameter [0-9]+|enemy in the pack: [0-9]+ of [0-9]+ groups?)"
                  r"| \(condition not evaluated\)")


START = {"share": "", "example": "No shared team could be used for this boss, so new tests start from example teams of an earlier day.",
         "strongest": "No shared team and no example team could be used for this boss, so new tests start from your strongest heroes."}  # by the kind in a file's name


def _aged(team, how):
    """What is said of a team that was not tested with the newest login: whose login it was tested with, and that it may still work."""
    made = _seconds(team["login_ms"])
    whose = (f"from your login of {_day_text(_date_of(made))}" if made else "from before your last login" if how == OLD else
             "from a file that does not name its login")
    return f"{whose}, not tested again since; it may still win"


def _numbers(numbers):
    """`3, 5 to 7` of ascending numbers."""
    runs = []
    for n in numbers:
        if runs and runs[-1][1] == n - 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return ", ".join(str(a) if a == b else f"{a} to {b}" for a, b in runs)


def _date_of(now):
    return datetime.datetime.fromtimestamp(now, datetime.timezone.utc).date()


FIGURE = re.compile(r"([0-9][0-9.,]*) ([^()]+?)((?: \((?:[^()]|\([^()]*\))+\))*)")  # `12 billion damage (average of 10 fresh test battles)`


def figure(text):
    """A result that starts with one number as `value`, `unit` and `note`, a sentence for each bracket after it; None for any other text."""
    got = FIGURE.fullmatch(text or "")
    notes = re.findall(r"\(((?:[^()]|\([^()]*\))+)\)", got[3]) if got else ()
    return {"value": got[1], "unit": got[2], "note": " ".join(f"{x[0].upper()}{x[1:].rstrip('.')}." for x in notes) or None} if got else None


def _day_text(date):
    return f"{date.day} {pages.MONTHS[date.month - 1]}"


def _count(row, sure=True):
    """A counter's count: `exact` only when it was seen since its last refresh and (`sure`) in the newest login; `up to` is `REFILLED`."""
    said = "up to" if row["state"] == "refilled" else "exact" if row["state"] == "seen" and sure else "at most"
    return {"left": int(row["left"]), "max": int(row["max"]), "said": said}


def _seconds(ms):
    """A stored time in ms as seconds, or None when it is none that a calendar has."""
    return None if levels.ms_text(ms) == "unknown" else ms // 1000


def _at(seconds):
    """The time as a whole number; it raises for one that no calendar has, so the drawing never meets one."""
    _date_of(seconds)
    return int(seconds)


def heroes(app, tids):
    """The heroes of a team in order: `id`, `name`, `face`, the address of the portrait or None, and `href`, the hero's page or None."""
    names, amap = pages.names_of(app.db, "unit", list(tids)), getattr(app, "art", None)
    root, ids = getattr(app, "art_root", None), [int(t) for t in tids]
    known = {r[0] for r in app.db.execute(f"SELECT id FROM heroes WHERE id IN ({','.join('?' * len(ids))})", ids)}
    return [{"id": t, "name": pages.tile_name(names, t) or "a hero", "face": (art.url(amap, root, "unit", t) or None) if amap else None,
             "href": f"/hero/{t}" if t in known else None} for t in ids]


AN_EVENT = "An event"  # one whose name is not known; the sheet has "?" or nothing for it


def event_words(row):
    """An event in a player's words: without its ids, and without its name when that is not in English or not known."""
    text = _IDS.sub("", str(row.get("text", ""))).removeprefix("closes: ")
    if not text.strip("? "):
        return AN_EVENT
    if CJK.search(text):
        return "An event whose name is not in English"
    return re.sub(r"^item [0-9]+ expires$", "An item in your bag expires", text).replace(" - ", ", ")


def _over(row, now):
    """Whether what the row is for has closed since the sheet was made."""
    return 0 < (row.get("closes") or 0) <= now


def made(doc):
    """When the sheet was made in seconds, None when it does not say."""
    return _seconds(doc["now"] * 1000) if type(doc.get("now")) is int else None


def _joins(row, now):
    """Whether a row holds what `join` reads."""
    try:
        if row["mode"] == "stage-line" and "why" not in row and row["cap"] - row["done"] > MAX_AHEAD:
            return False  # each stage ahead is looked at: a broken number would never end
        join([row], [], None, now)
        _over(row, now)
        return row["mode"] in KNOWN and datetime.date.fromisoformat(row["date"]).isoformat() == row["date"]
    except Exception:  # noqa: BLE001 - whatever a sheet file can cause
        return False


# ---- the parts of the page
class _Day:
    """What the cards of one request share: the app, the account, the names and the saved results."""

    def __init__(self, app, name, doc, now):
        self.app, self.name, self.now, self.names = app, name, now, modes_pages.names_doc(app)
        root = getattr(app, "modes_root", None)
        self.broken = []  # the parts of the sheet that cannot be read, in a player's words
        self.login = self.read(doc, "newest_login", int, 0, "login")  # 0: the sheet does not say
        results, self.newest = read_results(root, name, self.login, since_block(doc)) if root else ([], self.login * 1000)
        self.tested = _seconds(modes.newest_result_login(results))
        self.since = since_block(doc, self.newest)
        self.older = doc["version"] != VERSION
        if not self.older and since_block({**doc, "newest_login": self.login}) is None:
            self.broken.append("changes of the roster")
        self.bad_files = [r["file"] for r in results if r["error"]]
        self.roster, self.roster_text, _cmd = modes_pages._roster(app, name)
        at = self.read(doc, "next_daily", (int, type(None)), None, "time of the next reset")
        self.reset = at or (self.login // DAY + 1) * DAY  # the counts beside the rows hold until then
        self.counted = self.reset > now
        newest = upgrades.latest_login(app, name)
        self.newer = None if newest is None or not self.login else newest if newest // 1000 > self.login else 0  # in ms; None: not known
        self.stated, self.stated_why = read_progress(app.today_root, name)
        rows = self.read(doc, "rows", list, [], "list of battles")
        good = [r for r in rows if _joins(r, now)]
        self.lost = len(rows) - len(good)  # the rows that cannot be drawn; `cards` adds to it
        good = [r for r in good if not _over(r, now)]
        ahead = {r["first"] + n for r in good if r["mode"] == "stage-line" and "why" not in r for n in range(r["done"], r["cap"])}
        self.tries = line_tries(app.site.saved(ahead), modes.read_crystals(Path(root).parent / "web" / modes.STARTS_FILE) if root else ())
        self.rows = join(good, results, self.roster, now, self.newest, self.stated, self.tries, self.since)
        if getattr(app, "facts", None) is not None:
            app.facts.ensure(results)  # the stored battles' times, filled in the background

    def read(self, doc, key, kind, instead, words):
        """The sheet's value of `key`, else `instead`, and then `broken` names it. A number is a time, so one that no calendar has is none."""
        got = doc.get(key)
        if isinstance(got, kind) and not (isinstance(got, int) and _seconds(got * 1000) is None):
            return got
        self.broken.append(words)
        return instead

    def of(self, date):
        return [r for r in self.rows if r["date"] == date.isoformat()]

    def state(self, row):
        return target_state(row, self.counted)

    def title(self, row):
        if row["mode"] == "stage-line":
            return (f"{row['kind']} stages" if row["kind"] else "Stages") + (f", stage {row['done'] + 1}" if "why" not in row and row["done"] < row["cap"] else "")
        label = modes_pages.mode_label(self.names, row["mode"])
        if "why" in row:
            return label
        if row["mode"] == "dream-realm":
            return f"{label}: {modes_pages.boss_label(self.app, self.names, row['boss']) or modes_pages.UNKNOWN}"
        if row["mode"] == "primal-lord":
            return f"{label}: {modes_pages._unit_name(self.app, row['boss_unit']) if row['boss_unit'] else modes_pages.UNKNOWN}"
        if row["mode"] == "dream-hunt":
            return f"{label}: week {row['week']} of {row['weeks']}"
        if row["mode"] == "stellar-ascent":
            floors = f", {modes_pages._floors_text([f for f, _group in row['floors']])}" if row["floors"] else ""
            return f"{label}: raid {row['raid']}, phase {row['phase']}{floors}"
        if not row["floors"]:
            at = modes_pages.tower_floor(self.names, row["mode"], row.get("group"))
            return f"{label}: {at[0]}" if at else label
        at = modes_pages.tower_floor(self.names, row["mode"], row["floors"][0][1])
        floors = modes_pages._floors_text([f for f, _group in row["floors"]])
        return f"{label}: {at[0] if at else modes_pages.UNKNOWN}, {floors}"

    def link(self, team):
        return modes_pages._variant_href(team["result"], {"which": team["which"], "teams": team["fields"]})

    def battle(self, row, boss=None):
        """A battle with the best saved team, else why there is none, with the team that does not count. `boss` names the one that a kill opens."""
        out = {"boss": boss, "state": row.get("now", row["state"]), "bosses": [], "none": None, "teams": [],
               "start": self.start(row) if row["mode"] == "dream-realm" else None}
        if row["team"] is None:
            if row["mode"] == "dream-hunt":
                out["bosses"] = [b or modes_pages.UNKNOWN for b in modes_pages.hunt_bosses(self.app, self.names, row["group"])]
            out["none"] = NO_TEAM[row["none"][0]]
            out["teams"] += [self.drawn(row, row["none"][2], "unusable")] if len(row["none"]) > 2 else []
            out["teams"] += [self.drawn(row, row["near"], "other-strength")] if row.get("near") else []
            return out
        out["teams"].append({**self.drawn(row, row["team"], "best"), "limit": out["state"] == UNFINISHED,
                             "aged": _aged(row["team"], row["age"]) if out["state"] == STALE else None})
        out["teams"] += [self.drawn(row, row["fresh"], "newest-login")] if row["fresh"] else []
        return out

    def drawn(self, row, team, kind):
        """A saved team of a battle; `kind` is one of `TEAMS`. `aged`: whose login it was tested with, `limit`: its search ended on its limit.
        `figure`: the number in `text` with its unit and what `text` says beside it, None when it is not one number."""
        return {"kind": kind, "href": self.link(team), "text": team["text"], "aged": None, "limit": False,
                "figure": figure(team["text"]), "fields": [
            {"title": modes_pages._team_title(self.app, self.names, team["result"], f) if row["mode"] == "dream-hunt" else None,
             "heroes": heroes(self.app, f["heroes"])} for f in team["fields"]]}

    def after(self, row):
        """The battle that a kill of the boss opens, with its team."""
        follows = {**row, **row["next"], "next": None, "now": row["next"]["state"]}
        return self.battle(follows, modes_pages.boss_label(self.app, self.names, follows["boss"]) or modes_pages.UNKNOWN)

    def start(self, row):
        """Where the search for a Dream Realm level starts when no file of `tools.starts write` is from a shared lineup, in one sentence."""
        root, before = getattr(self.app, "modes_root", None), f"dream-realm-L{row['level']}-"
        try:
            names = [p.name for p in (Path(root) / self.name / f"starts-{row['date']}").iterdir()] if root else []
        except OSError:  # most days before the first run have no folder
            names = []
        kinds = {kind for kind in START for name in names if name.startswith(before + kind) and name.endswith(".json")}
        return None if "share" in kinds else next((START[k] for k in ("example", "strongest") if k in kinds), None)

    def standing(self, row):
        """Whether a team is ready for every floor, in one sentence, and what stops it."""
        state, stop = row["state"], row["stop"]
        if row["mode"] == "stellar-ascent":
            sure = [t[0] for t in row["teams"] if t[2] is not None and _is_sure(t[2]["result"])]
            top = f"Floor {max(sure)} is the highest with a team that won every test, and beating it also clears the floors below it. " if sure else ""
            return top + self._standing(row, state, stop)
        return self._standing(row, state, stop)

    @staticmethod
    def _standing(row, state, stop):
        if state == READY:
            return "A ready team for every open floor."
        if stop is None:
            return ""
        first = row["floors"][0][0]
        text = f"Ready teams for {floors_text(first, stop['floor'] - 1)}. " if stop["floor"] > first else ""
        if state == STALE:
            team = next(t[2] for t in row["teams"] if t[0] == stop["floor"])
            return f"{text}The team for floor {stop['floor']} is {_aged(team, stop['age'])}."
        text += f"Floor {stop['floor']} has no ready team"
        if stop.get("cut"):
            return text + ": " + NO_TEAM["cut"][:1].lower() + NO_TEAM["cut"][1:]
        if stop["none"]:
            return f"{text} that you can play. {NO_TEAM[stop['none']]}"
        if stop["tried"] is None:
            return text + (" yet: the tests ended before it." if state == UNFINISHED else " yet.")
        near = f"closest try {stop['tried']}" if stop["wins"] else "every try was lost"
        if state == BLOCKED:
            return f"{text}: a full round of tests found none ({near})."
        return f"{text}: {near}" + (". It was not a full round of tests." if stop["new"] else ", before your last login.")

    def line(self, row):
        """A stage line: how far its winning teams reach, the team of the next stage, and the next stages one by one. All None or empty when it is passed."""
        out = {"href": f"/line/{int(row['line'])}", "passed": row["state"] == DONE, "reach": None, "team": None, "next": []}
        if out["passed"]:
            return out
        said = f"Your teams reach stage {row['done'] + row['walk']} without a gap." if row["walk"] else ""
        if row["end"]:
            number, got = row["end"]
            tried = ("no winning team found yet with your newest login" if got["lost"] and got["team"] else "no winning team found yet") if got["tried"] else "not tested yet"
            said += f" Stage {number}: {'no team to use yet' if got['wrong'] else tried}."
        out["reach"] = said.strip()
        shown = row["team"] or row["ahead"][0][1]["wrong"]
        if shown:
            out["team"] = {"stage": row["done"] + 1, "counts": bool(row["team"]), "href": f"/stage/{int(row['first'] + row['done'])}",
                           "text": self.tried(row["ahead"][0][1]), "heroes": heroes(self.app, shown["team"])}
        groups = {}
        for number, got in row["ahead"]:
            groups.setdefault(self.tried(got), []).append(number)
        out["next"] = [{"stages": _numbers(ns), "count": len(ns), "text": what} for what, ns in groups.items()]
        return out

    @staticmethod
    def tried(got):
        """What the tests of a stage say, in one phrase."""
        if got["wrong"]:
            why = NO_TEAM[got["why"][0]].rstrip(".")
            return f"{got['wrong']['text']}, but not a team to use: {why[:1].lower()}{why[1:]}"
        if got["team"] is None:
            return "no winning team found yet" if got["tried"] else "not tested yet"
        text = got["team"]["text"] if got["sure"] else f"{got['team']['text']}, so not ready yet"
        text += "; the tests with your newest login found no winning team" if got["lost"] else ""
        return text if got["age"] == NEW else f"{text}, {_aged(got['team'], got['age'])}"

    def progress(self, row):
        """How far the account is in a tower or a line, who says so, and the command that states another place; None for a sheet made before the
        towers had a unit."""
        if not row.get("unit"):
            return None
        what = "stage" if row["mode"] == "stage-line" else "floor"
        source = row.get("source") if row.get("source") in PLACE else None
        return {"what": what, "done": int(row["done"]) if source else None, "source": source, "at": _seconds(row["source_ms"]) if source else None,
                "command": f"python -m tools.today at --acct {self.name} {row['unit']}={what.upper()}"}

    def tower(self, row):
        """The floors of a tower: what to sweep, a row for each run of floors with one team (`run`), and the floors that lack one. `starts`: the
        first of `rows` is of the floor to play next."""
        out = {"sweep": list(map(int, row["sweep"])) if row.get("sweep") else None, "open": bool(row["floors"]), "next_unlock": None,
               "starts": False, "rows": [], "passed": [], "lacking": [], "uncompared": False}
        if not row["floors"]:
            later = row.get("next_unlock")
            return {**out, "next_unlock": datetime.date.fromisoformat(later).isoformat() if later else None}
        best = [t[2]["result"] for t in row["teams"] if t[2] is not None]
        best = [{**r, "login_ms": max(r["login_ms"], self.newest)} if r["login_ms"] and age(r, self.newest, self.since) == NEW else r for r in best]  # no note
        other, runs = modes_pages._group_floors(self.app, self.names, row["mode"], best, self.roster)
        for passed, (kind, got) in runs:
            out["passed" if passed else "rows"].append(self.run(got) if kind == "group" else self.result(got))
        out["rows"] += map(self.result, other)
        first = row["teams"][0][2]
        out["starts"] = first is not None and bool(out["rows"]) and out["rows"][0]["href"] == modes_pages._link(first["result"])
        lacking = {}
        for floor, _group, team, why in row["teams"]:
            if team is None:
                lacking.setdefault(why[0], []).append((floor, why[2] if len(why) > 2 else None))
        for code, rows in lacking.items():
            where = modes_pages._floors_text([floor for floor, _wrong in rows])
            out["lacking"].append({"floors": where[0].upper() + where[1:], "text": NO_TEAM[code], "unusable": [
                {"floor": floor, "href": self.link(wrong), "text": wrong["text"]} for floor, wrong in rows if wrong]})
        return {**out, "uncompared": row["mode"] == "stellar-ascent" and bool(best)}

    def result(self, res):
        """A saved result as a row of a tower, as `modes_pages._row` lists it."""
        at = modes_pages.tower_floor(self.names, res["mode"], res["teams"][0].get("stage")) if len(res["teams"]) == 1 else None
        title = modes_pages.heading(self.app, self.names, res)
        return {"href": modes_pages._link(res), "title": title, "label": f"Floor {at[1]}" if at else title,
                "teams": [heroes(self.app, h) for h in modes_pages._hero_lists(res["teams"])],
                "text": modes_pages.result_words(self.app, res) or res["score_text"] or "no score",
                "note": "Made before your last level-up." if modes.stale(res, self.newest) else "",
                "saved": None if res["mtime"] is None else _at(res["mtime"]), "floors": 1}

    def run(self, got):
        """The same for a run of floors with one team, as `modes_pages._group_row` lists it."""
        name, first, last, res = got[0][0], got[0][1], got[-1][1], got[0][2]
        seeds = {x[2]["teams"][0]["seeds"] for x in got}  # every one of them won
        text = (f"one team, {min(seeds):g} of {min(seeds):g} test battles on every floor" if len(seeds) == 1 else
                f"one team, won every test battle on every floor ({min(seeds):g} to {max(seeds):g} a floor)")
        times = [modes_pages.time_text(self.app, x[2]) for x in got]
        note = f"Average winning battle {sum(float(t.split()[3]) for t in times) / len(times):.1f} s." if all(times) else ""
        old = [x[1] for x in got if modes.stale(x[2], self.newest)]
        if old:
            note += (" " if note else "") + ("Made before your last level-up." if len(old) == len(got) else
                                             "Floors " + ", ".join(map(str, old)) + " were made before your last level-up.")
        return {"href": modes_pages._link(res), "title": f"{name}, floors {first} to {last}", "label": f"Floors {first} to {last}",
                "teams": [heroes(self.app, res["teams"][0]["heroes"])], "text": text, "note": note,
                "saved": _at(max(x[2]["mtime"] or 0 for x in got)), "floors": len(got)}

    def card(self, row):
        """The card of one row; None for a mode that is not open. `bare`: no part of the target has a team that can be played. `meter` and
        `foes`: how far the tower or line is and the bosses, as Home's panel has them."""
        from gamelab.web import home
        if row.get("closed"):
            return None
        out = {"mode": row["mode"], "title": self.title(row), "state": shown_state(row, self.state(row)), "bare": True, "why": None, "attempts": None, "read": None,
               "closes": None, "assumed": [], "standing": None, "progress": None, "line": None, "tower": None, "battles": [],
               "meter": None, "foes": []}
        if "why" in row:
            return {**out, "why": NOT_KNOWN.get(row["step"], "This could not be worked out (see Details).")}
        out["meter"] = home._meter(row.get("done"), row.get("cap"), row["sweep"][1] if row.get("sweep") else home._reach(row))
        foes = home._boss(self, row)[1] if row["mode"] not in home.GROUPS else []
        out["foes"] = heroes(self.app, foes) if foes else []
        if row.get("attempts") and self.counted:
            out["attempts"] = _count(row["attempts"], self.newer == 0 and row["date"] == _date_of(self.now).isoformat())
        if old_source(row, 0, self.login):  # one older than the last reset only is what `reasons` say
            at = _at(row["source_ms"] // 1000)
            out["read"] = {"what": SOURCE[row["mode"]], "at": at}
        if row["mode"] == "primal-lord":
            out.update(closes=_at(row["closes"]), assumed=["closes"])
        elif self.now < (row.get("closes") or 0) < self.now + FAR:
            out["closes"] = _at(row["closes"])
        out["assumed"] += ["calendar"] if row.get("note") else []
        if "teams" in row:
            bare, stop = bool(row["teams"]) and all(t[2] is None for t in row["teams"]), row["stop"] or {}
            untried = bare and row["state"] == MISSING and stop.get("tried") is None and stop.get("none") is None  # `lacking` says the same
            out.update(standing=None if untried else self.standing(row) or None, progress=self.progress(row), tower=self.tower(row))
            return {**out, "bare": bare}
        if row["mode"] == "stage-line":
            out.update(progress=self.progress(row), line=self.line(row))
            return {**out, "bare": all(got["team"] is None for _n, got in row.get("ahead", ())) and not out["line"]["passed"]}
        out["battles"] = [self.battle(row)] + ([self.after(row)] if row.get("next") else [])
        return {**out, "bare": all(b["none"] for b in out["battles"])}

    def cards(self, date):
        """(the cards of a day, the sentence that stands there without any)."""
        out, lost = [], self.lost
        for row in self.of(date):
            try:
                self.title(row)  # what the count names it by
                card = self.card(row)
            except Exception:  # noqa: BLE001 - whatever a sheet file can cause: the other cards stand
                self.lost += 1
                self.rows = [r for r in self.rows if r is not row]  # and it is not counted
                continue
            out += [card] if card else []
        out.sort(key=lambda c: (KNOWN.index(c["mode"]), c["title"]))
        return out, None if out else "None of these modes is open." if self.lost == lost else "This part could not be shown."


def _counts(day, date, name):
    """How many of the open targets are ready on the day `date`, and the others by state; `name` is one of `today`, `tomorrow` and `plan`."""
    ready, count, rest = tally(day.of(date), day.counted)
    return {"day": name, "date": date.isoformat(), "ready": ready, "open": count,
            "rest": [{"state": s, "targets": [day.title(r) for r in rows]} for s, rows in rest.items()]}


PEOPLE = "No simulation yet. Its opponents are other players or drawn anew, so no team can be tested ahead of them."
WHY_NOT = {"none": "No simulation yet.", "modes": "No card here yet. Its tested teams, if there are any, are on Modes.",
           "new": "A new event that has not been read yet, so no simulation.", "people": PEOPLE,
           "start": "You have not started them, so they are not counted.", "unsure": "No simulation yet. Whether it is open now was not read.",
           "past": "From an earlier phase of the season, so no teams are looked up for it.", "line": "Stages that this page does not know yet.",
           "card": "It gets a card here when the targets are made again."}
FAR = 300 * DAY  # an end so far away is none to tell a player
OTHERS_AHEAD = 21 * DAY  # a mode without a simulation that closes later is not among the ends


def _others(others, now):
    """What is open, or opens soon, and has no card: a line for each mode with one reason and the times it opens and closes. `others` is the
    sheet's; None for a sheet of an older version, which has none. Entries of one name are one mode, those without a name are not joined. An entry of
    an earlier phase counts only when there is no other, and one that is open now goes before one that opens later."""
    if not others:
        return None
    found = {}
    for n, x in enumerate(others["rows"]):
        at, opens = int(x["closes"]), int(x.get("opens") or 0)
        if at and at <= now:
            continue
        known = x["name"] and not CJK.search(x["name"]) and x["name"].strip("? ")
        found.setdefault(x["name"] if known else n, []).append((x["why"], opens if opens > now else 0, at))
    rows = []
    for name, entries in found.items():
        entries = [x for x in entries if x[0] != "past"] or entries
        why, opens, _end = min(entries, key=lambda x: x[1])
        closes = [at for _why, _opens, at in entries]
        at = max(closes) if all(closes) else 0  # 0: an entry whose end is not known
        rows.append({"name": name if isinstance(name, str) else AN_EVENT, "text": WHY_NOT.get(why, "No card for it yet."),
                     "opens": _at(opens) if opens else None, "closes": _at(at) if 0 < at < now + FAR else None})
    return {"rows": rows, "quiet": int(others["quiet"]) if others["quiet"] else 0}


def ends(doc, now, others=()):
    """[(text, time, days from today)] of what ends soon, the soonest first: the events of the next days, and further on the modes without a
    simulation (`others`, the rows of `_others`) that close. None when the events were not read."""
    events = doc["events"]
    if not events.get("read"):
        return None
    again = {(x["type"], x["id"], x["time"]) for x in events["rows"] if x["kind"] == "opens"}
    items = {}
    for row in events["rows"]:
        if row["kind"] == "closes" and (row["type"], row["id"], row["time"]) in again:
            continue  # it goes on: the next round opens as this one closes
        if row["kind"] in ENDS and now < row["time"] <= now + int(events["days"]) * DAY:
            items.setdefault((row["time"], event_words(row)), row)
    found = [(text[:1].upper() + text[1:], at) for at, text in items]
    found += [(x["name"], x["closes"]) for x in others if x["closes"] and now < x["closes"] < now + OTHERS_AHEAD and not any(text.startswith(x["name"]) for text, _at in found)]
    return [(text, at, (_date_of(at) - _date_of(now)).days) for text, at in sorted(found, key=lambda x: x[1])]


def _ends(doc, now, others, hosted=None):
    """`ends` for the page, with the number of `days` it looks ahead; `rows` is None when the events were not read. A `hosted` copy counts no days to an end."""
    rows = ends(doc, now, others)
    return {"days": None if rows is None else int(doc["events"]["days"]),
            "rows": rows and [{"text": text, "time": _at(at), "days": None if hosted else days} for text, at, days in rows]}


NO_FOLLOW = ("check", "season")  # a plan with one of these reasons is not to be followed


def _upgrade(app, name, now):
    """The first steps of the upgrade plan (None: they could not be read, or there is no plan) and why it may be off, as `/upgrades` says it. `costs`: they are as the plan says."""
    plan, _why = upgrades.load(getattr(app, "upgrades_root", None), name)
    out = {"plan": plan is not None, "login": None, "reasons": [], "follow": False, "costs": False, "steps": None, "command": f"python -m tools.upgrades all --acct {name}"}
    if plan is None:
        return out
    try:
        why = upgrades._reasons(app, name, plan, now)
        out.update(login=_seconds(plan["stamp"].get("login_ms")), reasons=[{"about": about, "text": text} for about, text in why],
                   follow=not set(dict(why)) & set(NO_FOLLOW), costs="pack" not in dict(why))
        out["steps"] = upgrades.now_items(upgrades._Words(app, plan), plan)[:3]
    except Exception:  # noqa: BLE001 - whatever a plan file can cause; /upgrades says what
        pass
    return out


def _reset_in(at, now):
    """The seconds to the next daily reset: `at`, a reset, carried on by whole days."""
    return at - now if at > now else DAY - (now - at) % DAY


def _claims(doc, now, sure=True):
    """What is left to claim; `count` is None when its own reset has passed, `unsure` when it may not be open for the account."""
    items = []
    for c in doc["counters"]:
        if c["role"] not in ("claim", "chore"):
            continue
        what = f"{c['mode']}: {c['noun']}" if c["mode"][:1].isupper() else c["noun"][:1].upper() + c["noun"][1:]
        what += " (this week)" if c["kind"] == "weekly" else ""
        if c["next_refresh"] <= now:
            items.append({"text": what, "count": None, "unsure": False})  # its count was refilled since the sheet was made
        elif c["left"]:
            items.append({"text": what, "count": _count(c, sure), "unsure": c["open"] != "open"})
    return items


def _events(doc):
    """The events of the Details fold."""
    return {"why": str(doc["events"]["why"]) if doc["events"].get("why") else None,
            "rows": [f"{pages.utc_text(x['time'])} {x['text']}" for x in doc["events"].get("rows", ()) if not CJK.search(str(x["text"]))]}


def _details(day, doc, events):
    """The Details fold: the file, the ids and the texts of what was not resolved."""
    rows = []
    for r in day.rows:
        ids = ", ".join(f"{k} {json.dumps(v)}" for k, v in sorted(r.items())
                        if k not in ("mode", "date", "team", "none", "near", "teams", "note", "step", "closed", "next", "state", "stop", "now", "age", "fresh", "ahead", "end") and v is not None)
        after = r.get("next")
        ids += f", next {json.dumps({k: after[k] for k in ('boss', 'std_level', 'level')})}" if after else ""
        files = [t[2]["file"] for t in r.get("teams", ()) if t[2]] if "teams" in r else [r["team"]["file"]] if r["team"] else []
        tries = [f"floor {t[0]}: {t[3][1]}" for t in r.get("teams", ()) if t[3] and t[3][0] == "nowin"]
        said = ", ".join(files + tries) or (r["none"][1] if r["none"] else "")
        if r.get("near"):
            said += f": {r['near']['file']}"
        if r["none"] and r["mode"] in PC_ROWS:
            said += f" (searched by the row {PC_ROWS[r['mode']]} of scripts/pc.py)"
        rows.append({"date": r["date"], "mode": r["mode"], "ids": ids, "team": said, "state": day.state(r) or "closed"})
    return {"made": pages.utc_text(doc.get("now")), "login": levels.ms_text(day.login * 1000) if day.login else "unknown", "file": f"today/{day.name}-sheet.json", "rows": rows,
            "stated": day.stated_why or None, "unread": day.bad_files, "events": events}


def _command(name):
    return f"python -m tools.today sheet --acct {name or 'NAME'}"


def reasons(day, today, shown):
    """[(what it is about, one sentence)] of why the targets may be off; [] without a reason."""
    said = []
    if shown != today:
        said.append(("old", "Today's targets are not known yet." + (
            f" These are from {_day_text(shown)}, so bosses, floors and counts may have changed." if shown else "")))
    elif day.login and day.login < day.now // DAY * DAY:  # above another day only the counts that a week holds are shown
        said.append(("reset", "The login behind these targets is from before the last daily reset. A count here is what the reset refills, not what "
                              "you have used since."))
    if not day.login:
        said.append(("login", "The targets do not say which login they are from, so bosses, floors and counts may have changed."))
    elif day.newer is None:
        said.append(("login", "Your newest login is not known, so the counts may be lower now."))
    elif day.newer:
        said.append(("login", f"You have logged in since the targets were made ({_day_text(_date_of(day.newer // 1000))}), so bosses, floors and counts "
                              "may have changed."))
    if day.older:
        said.append(("version", "The targets were made by an older version of this site, so a team may be called older although nothing changed for it. "
                                "The site makes them again by itself."))
    if day.lost:
        said.append(("rows", f"{day.lost} target{'' if day.lost == 1 else 's'} could not be shown."))
    if day.broken:
        said.append(("part", f"This could not be read: {', '.join(day.broken)}."))
    return said


# the cases in which the line on age turns amber, the first that holds giving its sentence (DESIGN.md, section 8)
WARN = ("rows", "part", "roster", "plan", "plan-check", "plan-season", "old", "login", "plan-login", "plan-pack")


def _freshness(day, made, up, today, shown, hosted):
    """The one line on age: `line` and `later` (`home.age_line`), `warn` (the amber sentence or None) and `rows`, what each source is from and
    what renews it. `made`: when the sheet was made, `up`: `_upgrade`'s."""
    from gamelab.web import home  # it imports this module; the sentences are the same there

    def on(seconds):
        return f"on {_day_text(_date_of(seconds))}"

    targets = "the day's targets" if hosted else "today's targets"
    say = home._Say(day.app, day.now)
    line = home.age_line(say, [(targets, day.login or None)] + ([("the upgrade plan", up["login"])] if up["plan"] else []))
    checked = day.roster is not None and day.roster["source"] != "the cache"
    said = {x["about"]: x["text"] for x in home._sheet_reasons(day, today, shown) if x["about"] != "old" or not hosted}
    said.update({f"plan-{x['about']}": home.SAID[f"plan-{x['about']}"] for x in up["reasons"]})
    if up["plan"] and up["steps"] is None:
        said["plan"] = "The upgrade plan could not be read, so no purchase is shown."
    if not checked:
        said["roster"] = "Your roster has not been read, so your teams are not fully checked against it."
    newest, made = _seconds(upgrades.latest_login(day.app, day.name)), _seconds(made * 1000) if isinstance(made, int) else None
    from_login = f"from your login {on(day.login)}" if day.login else "from a login that is not known"
    rows = [("Your newest login", f"{on(newest) if newest else 'not known'}. Renewed when the next login is read."),
            (targets, f"{'made ' + on(made) + ', ' if made else ''}{from_login}. The site makes them again after a new login and on a new day."),
            ("Upgrade plan", ("none yet" if not up["plan"] else f"from your login {on(up['login'])}" if up["login"] else "from a login that is not known")
             + ". Renewed when a new plan is made; the command is in Details."),
            ("Team tests", f"{'the newest are with your login ' + on(day.tested) if day.tested else 'none that name a login'}. Renewed when new tests are saved."),
            ("Your roster", day.roster_text)]
    return {"line": line, "later": say.later, "warn": next((home.SHORT.get(k, said[k]) for k in WARN if k in said), None),
            "rows": [{"name": name[:1].upper() + name[1:], "text": text[:1].upper() + text[1:]} for name, text in rows]}


def shown_day(day, today):
    """`today` when the sheet has a row for it, else its last day before, else its first; None without any."""
    if day.of(today):
        return today
    dates = sorted({datetime.date.fromisoformat(r["date"]) for r in day.rows})
    return max((d for d in dates if d < today), default=dates[0] if dates else None)


def _sheet(app, name, doc, now):
    """What the page says of the sheet: the `props["sheet"]` of `today_doc`."""
    day, today = _Day(app, name, doc, now), _date_of(now)
    shown, tomorrow = shown_day(day, today), today + datetime.timedelta(days=1)
    days = [("today" if shown == today else "plan", shown)] if shown else []
    hosted = pages.hosted(app)
    drawn = [(what, date, *day.cards(date)) for what, date in days]
    if shown == today and day.of(tomorrow):
        drawn.append(("tomorrow", tomorrow, *day.cards(tomorrow)))

    def part(what, name, make):
        """A part of the sheet, or None when it cannot be read: the other parts stand, and the banner names it."""
        try:
            return make()
        except Exception as err:  # noqa: BLE001 - whatever a sheet file can cause
            print(f"web: the {what} of the day sheet cannot be drawn ({type(err).__name__})", file=sys.stderr)
            day.broken.append(name)
            return None
    def title(what, date):  # on a hosted copy no day is called today or tomorrow: it is read later too
        return f"Planned for {_day_text(date)}" if hosted or what == "plan" else "Play" if what == "today" else f"Tomorrow, {_day_text(date)}"
    out = {"reset": now + _reset_in(day.reset, now), "runner": runner(app.today_root, name),
           "days": [{"day": what, "date": date.isoformat(), "title": title(what, date), "cards": cards, "said": said} for what, date, cards, said in drawn],
           "counts": [_counts(day, date, what) for what, date, *_ in drawn if day.of(date)],
           "others": part("other modes", "list of other modes", lambda: _others(day.read(doc, "others", (dict, type(None)), None, "list of other modes"), now))}
    both = part("events", "events", lambda: (_ends(doc, now, (out["others"] or {}).get("rows", ()), hosted), _events(doc))) or (None, None)
    out.update(ends=both[0], claims=part("counters", "counts left to claim", lambda: _claims(doc, now, day.newer == 0 and shown == today)),
               upgrade=_upgrade(app, name, now), details=_details(day, doc, both[1]))
    if day.lost:
        print(f"web: {day.lost} of {len(doc['rows'])} rows of the day sheet cannot be drawn", file=sys.stderr)
    out["reasons"] = [{"about": about, "text": text} for about, text in reasons(day, today, shown)]  # after the parts: it says what could not be drawn
    out["freshness"] = _freshness(day, doc.get("now"), out["upgrade"], today, shown, hosted)
    return out


RUNNER = {"running": "The PC is at work", "waiting": "The runs on the PC are waiting", "idle": "The PC has nothing to run now",
          "held": "The runs on the PC are on hold", "no-answer": "The PC does not answer", "stopped": "The runs on the PC have stopped"}


def _gone(root, name):
    """Whether no runner holds its lock: one that was killed, or a computer that restarted, leaves its last state behind."""
    try:
        import fcntl
        with open(Path(root) / f"{name}-daily.lock", "rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except (ImportError, BlockingIOError):  # no such locks on Windows, where no runner is
        return False
    except OSError:
        return True
    return True


def runner(root, name):
    """The state of the daily runner, from the `<name>-run.json` that `scripts/daily.py` writes: its word (of `RUNNER`), a sentence, the
    command that may help and the last login try; None without a file that can be used."""
    try:
        with open(Path(root) / f"{name}-run.json", encoding="utf-8") as f:
            doc = json.load(f)
        if doc["version"] != 1:
            return None
        if doc["state"] != "stopped" and doc["pid"] is not None and _gone(root, name):  # `once` ends without a pid
            doc = {**doc, "state": "stopped", "fix": f"scripts/daily.py --acct {name} run --detach",
                   "text": f"the runner is gone and left no word. It was {doc['state']}: {doc['text']}"}
        said = f"{RUNNER[doc['state']]} since {levels.ms_text(doc['since'])}{', run ' + doc['run'] if doc.get('run') else ''}: {doc['text']}."
        login = doc["login"]["text"] if doc.get("login") else ""
        said, fix, login = (CJK.sub("?", text) for text in (said, doc.get("fix") or "", login))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
        return None
    return {"state": doc["state"], "text": said, "fix": fix or None, "login": login or None}


def _refresh(app, name):
    """What the page says of the refresh of the roster: `error` is why it failed, None while it runs. None without one; asking starts it."""
    got = modes_pages._refresh_state(app, name)
    if got is None:
        return None
    running = got["state"] == "running"
    return {"running": running, "error": got["error"], "text": "Updating your heroes from your latest login. This page updates by itself." if running else
            "Your heroes could not be updated from your latest login."}


def today_doc(app, query, now):
    """The page as the document that React draws (`gamelab.web.ui`): plain data, nothing escaped. `sheet` is None when there is none that can be
    drawn, and stderr gets the reason. `seconds`: how often the live page asks for itself, None on a hosted copy. `query` is not read: the page has no options."""
    from gamelab.web import home  # it imports this module
    name = str(getattr(app.site, "name", None) or "")
    doc, why = load(getattr(app, "today_root", None), name)
    sheet = None
    if doc is not None:
        try:
            sheet = _sheet(app, name, doc, now)
        except Exception as err:  # noqa: BLE001 - whatever a sheet file can cause
            why = f"a sheet that cannot be drawn ({type(err).__name__})"
    if sheet is None:
        print(f"web: no day sheet: {why}", file=sys.stderr)
    refresh = _refresh(app, name)
    seconds = None if pages.hosted(app) else 4 if refresh and refresh["running"] else modes_pages.REFRESH_SECONDS
    return {"page": TITLE, "title": TITLE, "banners": [],  # this page has a line on age of its own, and `notes` are in its fold
            "props": {"account": home._label(name), "command": _command(name), "refresh": refresh, "seconds": seconds, "notes": list(app.banners), "sheet": sheet}}
