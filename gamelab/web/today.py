"""The day sheet of an account joined to its saved teams, and the page `/today` that draws it (SRV-19).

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
  each boss one whose search ended by itself. `done` (no floor left) and `sweep` (no battle needed) count with it.
- `unfinished`: the search ended on its limit of battles or before this floor, or it was no full one (`modes.full_search`).
- `blocked`: a full search with the newest login found no sure team for the first floor without one.
- `stale`: the team that is shown was not tested with the newest login, or its file names none. Dream Hunt has standard levels: never.
- `missing`: no team, or none the account can play. `unresolved`: the target is not known. A closed mode is no target.

**Progress the maintainer states** (`python -m tools.today at`, `NAME-progress.json`): the sheet holds it when it was made later. A
newer and higher one takes the passed floors off the page at once (`pass_floors`); a lower one needs a new sheet.

The page:
- **When there is a sheet.** `app.today_root` is set (`tools.web serve` sets it), `NAME-sheet.json` is one `check_doc` passes
  and it is the site's account's. Else the page holds only the command that makes one, and stderr gets one line with the
  reason. The same when the file cannot be drawn. A row that cannot be drawn is left out, and the banner counts it;
  any other broken key costs its own part only, and the banner names it. Without `next_daily` the reset is at 00:00 UTC.
- **Today is the UTC date of the request**, and the sheet has rows per date. A sheet without that date is old: the
  rows of the last day before today stand there instead, else those of its first day.
- **One banner** (`_banner`) names the login of the sheet, every reason why it may be off, and the command: no row for today, a
  login from before the last daily reset (00:00 UTC; the counts are what the reset refills), a newer login than the sheet's as
  `/upgrades` finds it, rows that cannot be drawn. A count whose own reset has passed since the sheet was made is not shown.
- **Only a count that was `seen` is exact**, and only when the sheet is of today and of the newest login; else it is "at most". One in the state `refilled` was full at its reset and nothing is known since, so
  the page says "up to" and why. A card whose target was read before the newest login says when; what is older than the last
  reset only, the banner says once.
- **A team is judged on the day it is for**: as of that day's 00:00 UTC, or now when that is later, so a hire that ends
  tonight does not put a team under Tomorrow. A floor has a team from one won battle on, Dream Hunt from one beaten boss on.
- **Words** are those a player knows, as on `/modes`: the names come from the cache, and every id, file name and standard
  level is in the closed Details fold. A text with a Chinese character is never shown.
- **A team tested at another standard level only** is shown as that, never as the best team for the battle.
- "Upgrade now" is the head of `/upgrades`: its banner when the plan may be off, then its first steps.
- Every string from a file goes through `html.escape`; no `style=` and no script of its own (the server's
  Content-Security-Policy). It refreshes itself as `/modes` does.
"""
import datetime
import hashlib
import html
import json
import re
import sys
from pathlib import Path

from gamelab.names import CJK
from gamelab.web import data, levels, modes, modes_pages, pages, upgrades

e = html.escape
TITLE = "Today"
CSS = '<link rel="stylesheet" href="/static/today.css">'
DAY = 86400
LABEL = {**modes.LABEL, "stage-line": "Stages"}
AHEAD = 10  # ASSUMED: a line is ready when so many stages from the position have a sure team
FLOOR_MODES = ("dura", "legend-trial", "stellar-ascent")
SURE = 3  # a sure floor team won every one of at least so many battles, as `tools.modes legend-trial --report` counts
READY, DONE, SWEEP, UNFINISHED, BLOCKED, STALE, MISSING, UNRESOLVED = (
    "ready", "done", "sweep", "unfinished", "blocked", "stale", "missing", "unresolved")
NEEDS_NOTHING = (READY, DONE, SWEEP)  # what the count of ready targets counts
# the other states, in the order they are told in, with their words
OPEN_STATES = {STALE: "from an older login", UNFINISHED: "not finished", BLOCKED: "blocked", MISSING: "none yet",
               UNRESOLVED: "not worked out"}
NEW, OLD, UNKNOWN = "new", "old", "unknown"  # the login of a result against the newest one
NOT_COVERED = ("the other open modes",)  # no rows yet, so not in the count
FETCH = re.compile(r"(?:^|/)fetch-(\d{8}T\d{6})Z$")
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
        full = modes.full_search(inputs, x["doc"])
        out.setdefault(x["stage"], []).extend({
            "login_ms": ms and int(ms), "file": x["file"], "name": x["file"], "team": team, "artifact": artifact, "wins": wins, "seeds": seeds, "mark": mark, "full": full,
            "text": "" if not team else f"won {wins} of {seeds} test battles" if seeds else "test battles not recorded"}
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


def tally(rows):
    """(ready targets, open targets, {state: its rows}) of joined rows; the states are `OPEN_STATES`, only those there are."""
    states = [r["state"] for r in rows if r["state"]]
    return (sum(s in NEEDS_NOTHING for s in states), len(states),
            {s: [r for r in rows if r["state"] == s] for s in OPEN_STATES if s in states})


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
VERSION = 2  # 2: with `roster`. An older one is drawn, with a note, until the site has made a new one (`gamelab/web/refresh.py`)
KNOWN = ("dream-realm", "dream-hunt", "primal-lord", "stage-line", *FLOOR_MODES)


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
    made = team["login_ms"]
    whose = (f"from your login of {levels.ms_text(made)}" if made else "from before your last login" if how == OLD else
             "from a file that does not name its login (login not known)")
    return f"{whose}, not rechecked since; it may still work"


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


def _day_text(date):
    return f"{date.day} {pages.MONTHS[date.month - 1]}"


def _span(seconds):
    hours, minutes = int(seconds) // 3600, int(seconds) % 3600 // 60
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"


def _count(row, sure=True):
    """The markup of a counter's count: exact only when it was seen since its last refresh and (`sure`) in the newest login."""
    said = f'{int(row["left"])} of {int(row["max"])}'
    if row["state"] == "refilled":
        return f"<b>up to {said}</b> ({REFILLED})"
    return f'<b>{"" if row["state"] == "seen" and sure else "at most "}{said}</b>'


def event_words(row):
    """An event in a player's words, not escaped: without its ids, and without its name when that is not in English."""
    text = _IDS.sub("", str(row.get("text", ""))).removeprefix("closes: ")
    if CJK.search(text):
        return "An event whose name is not in English"
    return re.sub(r"^item [0-9]+ expires$", "An item in your bag expires", text)


def _over(row, now):
    """Whether what the row is for has closed since the sheet was made."""
    return 0 < (row.get("closes") or 0) <= now


def _joins(row, now):
    """Whether a row holds what `join` reads."""
    try:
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
        self.login_text = levels.ms_text(self.login * 1000) if self.login else "unknown"
        results, self.newest = read_results(root, name, self.login, since_block(doc)) if root else ([], self.login * 1000)
        self.since = since_block(doc, self.newest)
        self.older = doc["version"] != VERSION
        if not self.older and since_block({**doc, "newest_login": self.login}) is None:
            self.broken.append("changes of the roster")
        self.bad_files = [r["file"] for r in results if r["error"]]
        self.roster, self.roster_text, _cmd = modes_pages._roster(app, name)
        at = self.read(doc, "next_daily", (int, type(None)), None, "time of the next reset")
        self.reset = at or (self.login // DAY + 1) * DAY  # the counts beside the rows hold until then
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
        """The sheet's value of `key`, else `instead`, and then `broken` names it."""
        if isinstance(doc.get(key), kind):
            return doc.get(key)
        self.broken.append(words)
        return instead

    def of(self, date):
        return [r for r in self.rows if r["date"] == date.isoformat()]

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

    def team(self, row, label="Best saved team"):
        """The best saved team of a row that is one battle, else why there is none, with the team that does not count."""
        team = row["team"]
        if team is None:
            extra = ""
            if row["mode"] == "dream-hunt":
                bosses = modes_pages.hunt_bosses(self.app, self.names, row["group"])
                extra = f"<p>Bosses: {e(', '.join(b or modes_pages.UNKNOWN for b in bosses))}.</p>" if bosses else ""
            said = f'{extra}<p class="none">{e(NO_TEAM[row["none"][0]])}</p>'
            said += self.drawn(row, row["none"][2], "Saved team that does not count") if len(row["none"]) > 2 else ""
            return said + (self.drawn(row, row["near"], "Saved team at another strength") if row.get("near") else "")
        out = self.drawn(row, team, label)
        state = row.get("now", row["state"])
        if state == STALE:
            out += f'<p class="muted" data-stale="1">This team is {e(_aged(team, row["age"]))}.</p>'
        elif state == UNFINISHED:
            out += '<p class="muted">The tests ended on their limit of battles, so there may be a better team.</p>'
        if row["fresh"]:
            out += self.team({**row, "team": row["fresh"], "fresh": None, "now": READY}, "Best team of your newest login")
        return out

    def drawn(self, row, team, label):
        out = [f'<p><a href="{e(self.link(team))}">{label}</a>: {e(team["text"])}.</p>']
        for field in team["fields"]:
            if row["mode"] == "dream-hunt":
                out.append(f"<h4>{e(modes_pages._team_title(self.app, self.names, team['result'], field))}</h4>")
            out.append(modes_pages._mini_team(self.app, field["heroes"]))
        return "".join(out)

    def after(self, row):
        """The battle that a kill of the boss opens, with its team."""
        follows = {**row, **row["next"], "next": None, "now": row["next"]["state"]}
        name = modes_pages.boss_label(self.app, self.names, follows["boss"]) or modes_pages.UNKNOWN
        return f"<h4>After the kill: {e(name)}</h4>{self.team(follows)}{self.start(follows)}"

    def start(self, row):
        """Where the search for a Dream Realm level starts when no file of `tools.starts write` is from a shared lineup, in one sentence."""
        root, before = getattr(self.app, "modes_root", None), f"dream-realm-L{row['level']}-"
        try:
            names = [p.name for p in (Path(root) / self.name / f"starts-{row['date']}").iterdir()] if root else []
        except OSError:  # most days before the first run have no folder
            names = []
        kinds = {kind for kind in START for name in names if name.startswith(before + kind) and name.endswith(".json")}
        said = "" if "share" in kinds else next((START[k] for k in ("example", "strongest") if k in kinds), "")
        return f'<p class="muted" data-start="1">{said}</p>' if said else ""

    def standing(self, row):
        """Whether a team is ready for every floor, in one sentence, and what stops it."""
        state, stop = row["state"], row["stop"]
        if row["mode"] == "stellar-ascent":
            sure = [t[0] for t in row["teams"] if t[2] is not None and _is_sure(t[2]["result"])]
            top = f"Floor {max(sure)} is the highest with a sure team, and beating it also clears the floors below it. " if sure else ""
            return top + self._standing(row, state, stop)
        return self._standing(row, state, stop)

    @staticmethod
    def _standing(row, state, stop):
        if state == READY:
            return "A sure team for every open floor."
        if stop is None:
            return ""
        first = row["floors"][0][0]
        text = f"Sure teams for {floors_text(first, stop['floor'] - 1)}. " if stop["floor"] > first else ""
        if state == STALE:
            team = next(t[2] for t in row["teams"] if t[0] == stop["floor"])
            return f"{text}The sure team for floor {stop['floor']} is {_aged(team, stop['age'])}."
        text += f"Floor {stop['floor']} has no sure team"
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
        """The body of a stage line's card: how far its winning teams reach, the team of the next stage, and the next stages one by one."""
        page = f'<p><a href="/line/{int(row["line"])}">Every stage of this line</a></p>'
        if row["state"] == DONE:
            return "<p>You have passed every open stage.</p>" + page
        said = f"Teams up to stage {row['done'] + row['walk']}, without a gap." if row["walk"] else ""
        if row["end"]:
            number, got = row["end"]
            tried = ("no winning team found yet with your newest login" if got["lost"] and got["team"] else "no winning team found yet") if got["tried"] else "not tested yet"
            said += f" Stage {number}: {'no team to use yet' if got['wrong'] else tried}."
        out = f"<p><b>{e(said.strip())}</b></p>"
        shown = row["team"] or row["ahead"][0][1]["wrong"]
        if shown:
            name = f"Team for stage {row['done'] + 1}" if row["team"] else f"Saved team for stage {row['done'] + 1} that does not count"
            out += (f'<p><a href="/stage/{int(row["first"] + row["done"])}">{name}</a>: {e(self.tried(row["ahead"][0][1]))}.</p>'
                    + modes_pages._mini_team(self.app, shown["team"]))
        groups = {}
        for number, got in row["ahead"]:
            groups.setdefault(self.tried(got), []).append(number)
        items = "".join(f"<li>{'Stage' if len(ns) == 1 else 'Stages'} {e(_numbers(ns))}: {e(what)}</li>" for what, ns in groups.items())
        return f"{out}<p>The next {len(row['ahead'])} stages:</p><ul>{items}</ul>{page}"

    @staticmethod
    def tried(got):
        """What the tests of a stage say, in one phrase."""
        if got["wrong"]:
            why = NO_TEAM[got["why"][0]].rstrip(".")
            return f"{got['wrong']['text']}, but not a team to use: {why[:1].lower()}{why[1:]}"
        if got["team"] is None:
            return "no winning team found yet" if got["tried"] else "not tested yet"
        text = got["team"]["text"] if got["sure"] else f"team found, {got['team']['text']}, not sure"
        text += "; the tests with your newest login found no winning team" if got["lost"] else ""
        return text if got["age"] == NEW else f"{text}, {_aged(got['team'], got['age'])}"

    def progress(self, row):
        """How far the account is in a tower, who says so, and the command that states another floor."""
        said = {"login": "from your login of", "panel": "from the tower's screen, read on", "stated": "as you said on"}.get(row.get("source"))
        if not row.get("unit"):  # a sheet made before the towers had a unit
            return ""
        what = "stage" if row["mode"] == "stage-line" else "floor"
        known = f'Finished: {what} {int(row["done"])}, {said} {e(levels.ms_text(row["source_ms"]))}.' if said else "Your floor is not known, so this starts at floor 1."
        return (f'<p class="muted">{known} {"Further by now?" if said else "Tell it:"} '
                f'<code>python -m tools.today at --acct {e(self.name)} {e(row["unit"])}={what.upper()}</code></p>')

    def floors(self, row):
        swept = row.get("sweep")
        head = f"<p>Sweep {floors_text(*map(int, swept))} in the game, no battle needed.</p>" if swept else ""
        if not row["floors"]:
            later = row.get("next_unlock")
            after = f" The next floor opens on {_day_text(datetime.date.fromisoformat(later))}." if later else ""
            return f"{head}<p>{'There is no other open floor' if swept else 'You have passed every open floor'}.{after}</p>"
        best = [t[2]["result"] for t in row["teams"] if t[2] is not None]
        best = [{**r, "login_ms": max(r["login_ms"], self.newest)} if r["login_ms"] and age(r, self.newest, self.since) == NEW else r for r in best]  # no note
        out = (modes_pages._tower_table(self.app, self.names, row["mode"], self.name, best, self.roster, self.newest)
               if best else "")
        lacking = {}
        for floor, _group, team, why in row["teams"]:
            if team is None:
                lacking.setdefault(why[0], []).append((floor, why[2] if len(why) > 2 else None))
        for code, rows in lacking.items():
            where = modes_pages._floors_text([floor for floor, _wrong in rows])
            links = ", ".join(f'<a href="{e(self.link(wrong))}">floor {floor}, {e(wrong["text"])}</a>' for floor, wrong in rows if wrong)
            out += f'<p class="none">{e(where[0].upper() + where[1:])}: {e(NO_TEAM[code])}{" The saved results: " + links + "." if links else ""}</p>'
        if row["mode"] == "stellar-ascent" and best:
            out += ('<p class="muted">None of these results could be compared with a real battle of this mode yet, so they are less sure than '
                    "those of the other modes.</p>")
        return head + out

    def card(self, row):
        """The card of one row; "" for a mode that is not open."""
        if row.get("closed"):
            return ""
        body = f"<h3>{e(self.title(row))}</h3>"
        if "why" in row:
            said = NOT_KNOWN.get(row["step"], "This could not be worked out (see Details).")
            return f'<section class="day" data-mode="{e(row["mode"])}">{body}<p class="none">{e(said)}</p></section>'
        left = row.get("attempts")
        if left and self.reset > self.now:
            sure = self.newer == 0 and row["date"] == _date_of(self.now).isoformat()
            body += f"<p>Free attempts left today: {_count(left, sure)}.</p>"
        if old_source(row, 0, self.login):  # one older than the last reset only is what the banner says
            at = row["source_ms"] // 1000
            days = (_date_of(self.now) - _date_of(at)).days
            ago = {0: "today", 1: "yesterday"}.get(days, f"{days} days ago")
            body += (f'<p data-source="old">{SOURCE[row["mode"]]} was read from the game on {_day_text(_date_of(at))}, '
                     f"{pages.utc_text(at)[11:]} ({ago}). It may have changed since.</p>")
        if row["mode"] == "primal-lord":
            body += (f'<p>The fighting days end on {_day_text(_date_of(row["closes"]))}, {pages.utc_text(row["closes"])[11:]}, if they are counted '
                     "from the opening day, as we assume. How much health the boss has left now is not shown here.</p>"
                     '<p class="muted">New teams for this boss are not tested by themselves yet (OPT-74).</p>')
        elif self.now < (row.get("closes") or 0) < self.now + FAR:
            body += f'<p>Open until {_day_text(_date_of(row["closes"]))}, {pages.utc_text(row["closes"])[11:]}.</p>'
        if row.get("note"):
            body += ('<p class="muted">The calendar that was read ends before this day. We assume that it starts again from '
                     "the front.</p>")
        said = self.standing(row) if "teams" in row else ""
        body += f"<p><b>{e(said)}</b></p>" if said else ""
        body += (self.progress(row) + self.line(row) if row["mode"] == "stage-line" else
                 self.progress(row) + self.floors(row) if "teams" in row else self.team(row))
        body += self.start(row) if row["mode"] == "dream-realm" else ""
        body += self.after(row) if row.get("next") else ""
        return f'<section class="day" data-mode="{e(row["mode"])}" data-state="{e(row["state"])}">{body}</section>'

    def cards(self, date):
        out, lost = "", self.lost
        for row in self.of(date):
            try:
                out += self.card(row)
                self.title(row)  # what the count names it by
            except Exception:  # noqa: BLE001 - whatever a sheet file can cause: the other cards stand
                self.lost += 1
                self.rows = [r for r in self.rows if r is not row]  # and it is not counted
        return out or ("<p>None of these modes is open.</p>" if self.lost == lost else "<p>Nothing of this day can be drawn.</p>")


def _count_line(day, dates):
    """How many of the open targets are ready on each of `dates` [(date, its name)], the others by name, and what is not counted."""
    out = ""
    for date, name in dates:
        if day.of(date):
            ready, count, rest = tally(day.of(date))
            numbers = "".join(f", {len(rows)} {OPEN_STATES[s]}" for s, rows in rest.items())
            named = "".join(f" {OPEN_STATES[s].capitalize()}: {'; '.join(map(day.title, rows))}." for s, rows in rest.items())
            out += f'<p data-count="{name.lower()}"><b>{name}: {ready} of {count} ready{numbers}.</b>{e(named)}</p>'
    return f'{out}<p class="muted">Not counted yet: {e(", ".join(NOT_COVERED))}.</p>'


WHY_NOT = {"none": "no simulation yet", "modes": "no card here yet; its tested teams, if there are any, are on the page of all modes", "new": "a new event that has not been read yet, so no simulation",
           "people": "no simulation yet, and its opponents are other players or drawn anew, so no team can be tested ahead of them",
           "start": "you have not started them, so they are not counted", "unsure": "no simulation yet; whether it is open now was not read",
           "past": "from an earlier phase of the season, so no teams are looked up for it", "line": "stages that this page does not know yet",
           "card": "it gets a card here with the next sheet"}
FAR = 300 * DAY  # an end so far away is none to tell a player


def _others(others, now):
    """What is open, or opens soon, and has no card, each by its name with the reason and the times it opens and closes. `others` is the sheet's; ""
    for a sheet of an older version, which has none."""
    if not others:
        return ""
    items = []
    for x in others["rows"]:
        at = int(x["closes"])
        if at and at <= now:
            continue
        name = "An event" if not x["name"] or CJK.search(x["name"]) else x["name"]
        opens = int(x.get("opens") or 0)
        when = f" It opens on {_day_text(_date_of(opens))}, {pages.utc_text(opens)[11:]}." if opens > now else ""
        when += f" Open until {_day_text(_date_of(at))}, {pages.utc_text(at)[11:]}." if 0 < at < now + FAR else ""
        items.append(f'<li><b>{e(name)}</b>: {e(WHY_NOT.get(x["why"], "no card for it yet"))}.{when}</li>')
    rest = (f'<p class="muted">Not listed: {int(others["quiet"])} open shops, quests, passes, notices, gifts, votes, recruitment pools and other events without battles.</p>'
            if others["quiet"] else "")
    return _part("others", "Other open modes", f"<ul>{''.join(items)}</ul>{rest}")


def _ends(doc, now):
    events = doc["events"]
    if not events.get("read"):
        return "<p>The list of events could not be read.</p>"
    again = {(x["type"], x["id"], x["time"]) for x in events["rows"] if x["kind"] == "opens"}
    items = {}
    for row in events["rows"]:
        if row["kind"] == "closes" and (row["type"], row["id"], row["time"]) in again:
            continue  # it goes on: the next round opens as this one closes
        if row["kind"] in ENDS and now < row["time"] <= now + int(events["days"]) * DAY:
            items.setdefault((row["time"], event_words(row)), row)
    out = []
    for at, text in items:
        date = _date_of(at)
        days = (date - _date_of(now)).days
        when = {0: "today", 1: "tomorrow"}.get(days, f"in {days} days")
        out.append(f"<li><b>{e(text[:1].upper() + text[1:])}</b>: {_day_text(date)}, {pages.utc_text(at)[11:]} ({when})</li>")
    return f"<ul>{''.join(out)}</ul>" if out else f"<p>Nothing ends in the next {int(events['days'])} days.</p>"


def _upgrade(app, name, now):
    """The first steps of the upgrade plan, below the banner of `/upgrades` when the plan may be off."""
    link = '<p><a href="/upgrades">The whole upgrade plan</a></p>'
    plan, _why = upgrades.load(getattr(app, "upgrades_root", None), name)
    if plan is None:
        return "<p>There is no upgrade plan yet.</p>" + link
    note = ""
    try:
        note = upgrades.banner(name, plan, upgrades._reasons(app, name, plan, now))
        steps = re.findall("<li>(.*?)</li>", upgrades._now(upgrades._Words(app, plan), plan), re.S)[:3]
    except Exception:  # noqa: BLE001 - whatever a plan file can cause; /upgrades says what
        return note + "<p>The upgrade plan could not be read.</p>" + link
    return note + (f"<ol>{''.join(f'<li>{s}</li>' for s in steps)}</ol>" if steps else "<p>Nothing to buy now.</p>") + link


def _reset_in(at, now):
    """The seconds to the next daily reset: `at`, a reset, carried on by whole days."""
    return at - now if at > now else DAY - (now - at) % DAY


def _resets(app, reset, now, claims):
    """The part with the daily reset, carried on from `reset`, and the drawn `claims`. A hosted copy (WEB-15) names the time of
    day, and static/reset.js counts down to it by the reader's clock: a countdown of the export would be wrong an hour later."""
    left = _reset_in(reset, now)
    if not pages.hosted(app):
        return _part("resets", f"Resets in {_span(left)}", claims)
    at = (now + left) % DAY
    title = f'Resets <span id="reset" data-at="{at}">at {at // 3600:02d}:{at % 3600 // 60:02d} UTC</span>'
    return (f'<section class="part" id="resets"><h2>{title}</h2>{claims}</section>'
            '<script src="/static/reset.js" defer></script>')


def _claims(doc, now, sure=True):
    items = []
    for c in doc["counters"]:
        if c["role"] not in ("claim", "chore"):
            continue
        what = f"{c['mode']}: {c['noun']}" if c["mode"][:1].isupper() else c["noun"][:1].upper() + c["noun"][1:]
        what += " (this week)" if c["kind"] == "weekly" else ""
        if c["next_refresh"] <= now:
            items.append(e(what))  # its count was refilled since the sheet was made
        elif c["left"]:
            unsure = "" if c["open"] == "open" else ", if it is open for you"
            items.append(f"{e(what)}: {_count(c, sure)}{unsure}")
    return f"<ul>{''.join(f'<li>{x}</li>' for x in items)}</ul>" if items else "<p>Nothing left to claim.</p>"


def _event_lines(doc):
    """The events of the Details fold."""
    events = [f"<li>{e(pages.utc_text(x['time']))} {e(x['text'])}</li>" for x in doc["events"].get("rows", ())
              if not CJK.search(str(x["text"]))]
    why = f"<p>Events: {e(str(doc['events'].get('why')))}</p>" if doc["events"].get("why") else ""
    return f'{why}<ul>{"".join(events)}</ul>'


def _tech(day, doc, events):
    """The Details fold: the file, the ids and the texts of what was not resolved."""
    head = (f"<p>Sheet of {e(pages.utc_text(doc.get('now')))}, newest login {e(day.login_text)}: "
           f"<code>today/{e(day.name)}-sheet.json</code>. Make it again: <code>{e(_command(day.name))}</code>. {e(day.roster_text)}</p>")
    rows = ["<tr><th>Date</th><th>Mode</th><th>Ids</th><th>Saved team</th><th>State</th></tr>"]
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
        rows.append(f"<tr><td>{e(r['date'])}</td><td>{e(r['mode'])}</td><td>{e(ids)}</td><td>{e(said)}</td><td>{e(r['state'] or 'closed')}</td></tr>")
    table = f'<table class="modes-list">{"".join(rows)}</table>'
    why = f"<p>{e(day.stated_why)}</p>" if day.stated_why else ""
    why += f"<p>Result files that cannot be read: {e(', '.join(day.bad_files))}.</p>" if day.bad_files else ""
    return modes_pages._details("today-details", f"{head}{table}{why}{events}")


def _command(name):
    return f"python -m tools.today sheet --acct {name or 'NAME'}"


def _part(ident, title, body):
    return f'<section class="part" id="{ident}"><h2>{e(title)}</h2>{body}</section>'


def _banner(day, today, shown):
    """The one note above a sheet that may be off: the login it is from, every reason and the command; "" without a reason."""
    said = []
    if shown != today:
        said.append(("old", f"This sheet has no row for today ({_day_text(today)})." + (
            f" What stands here is its plan for {_day_text(shown)}, so bosses, floors and counts may have changed." if shown else "")))
    elif day.login and day.login < day.now // DAY * DAY:  # above another day only the counts that a week holds are shown
        said.append(("reset", "That login is from before the last daily reset. The counts here are what the reset refills, not what "
                              "you have used since."))
    if not day.login:
        said.append(("login", "It does not say which login it is from, so bosses, floors and counts may have changed."))
    elif day.newer is None:
        said.append(("login", f"The site does not know the newest login of {day.name}, so the counts may be lower now."))
    elif day.newer:
        said.append(("login", f"You have logged in since it was made ({levels.ms_text(day.newer)}), so bosses, floors and counts may "
                              "have changed."))
    if day.older:
        said.append(("version", "It was made by an older version of this site, so a team may be called old although nothing changed for it. The site makes "
                                "a new one by itself."))
    if day.lost:
        said.append(("rows", f"{day.lost} row{'' if day.lost == 1 else 's'} of it could not be drawn."))
    if day.broken:
        said.append(("part", f"Its {' and '.join(day.broken)} could not be read."))
    if not said:
        return ""
    return (f'<p class="banner" data-stale="{" ".join(dict(said))}">This sheet is from the login of '
            f'{"unknown date" if not day.login else e(day.login_text)}. {e(" ".join(text for _, text in said))} '
            f"Make a new one: <code>{e(_command(day.name))}</code>.</p>")


def _body(app, name, doc, now):
    day, today = _Day(app, name, doc, now), _date_of(now)
    shown = today
    if not day.of(today):
        dates = sorted({datetime.date.fromisoformat(r["date"]) for r in day.rows})
        shown = max((d for d in dates if d < today), default=dates[0] if dates else None)
    play = day.cards(shown) if shown else "<p>The sheet has no day to show.</p>"
    tomorrow = today + datetime.timedelta(days=1)
    if day.of(tomorrow) and shown == today:
        play += (f'<details class="tomorrow" data-key="today-tomorrow"><summary>Tomorrow ({_day_text(tomorrow)})</summary>'
                 f"{day.cards(tomorrow)}</details>")
    counts = _count_line(day, [(today, "Today"), (tomorrow, "Tomorrow")] if shown == today else [(shown, f"Plan for {_day_text(shown)}")] if shown else [])
    try:
        others = _others(day.read(doc, "others", (dict, type(None)), None, "list of other modes"), now)
    except Exception as err:  # noqa: BLE001 - whatever a sheet file can cause: the other parts stand
        print(f"web: the other modes of the day sheet cannot be drawn ({type(err).__name__})", file=sys.stderr)
        day.broken.append("list of other modes")
        others = ""
    gone = "<p>This part of the sheet cannot be drawn.</p>"
    try:
        ends, lines = _ends(doc, now), _event_lines(doc)
    except Exception as err:  # noqa: BLE001 - whatever a sheet file can cause: the other parts stand
        print(f"web: the events of the day sheet cannot be drawn ({type(err).__name__})", file=sys.stderr)
        day.broken.append("events")
        ends, lines = gone, ""
    try:
        claims = _claims(doc, now, day.newer == 0 and shown == today)
    except Exception as err:  # noqa: BLE001 - the same
        print(f"web: the counters of the day sheet cannot be drawn ({type(err).__name__})", file=sys.stderr)
        day.broken.append("counts left to claim")
        claims = gone
    old = _banner(day, today, shown)  # after the parts: it says what could not be drawn
    if day.lost:
        print(f"web: {day.lost} of {len(doc['rows'])} rows of the day sheet cannot be drawn", file=sys.stderr)
    if day.roster is None or day.roster["source"] == "the cache":  # no roster file: `/modes` says the same sentence
        old += f'<p class="banner" data-roster="none">{e(day.roster_text)}</p>'
    title = f"Plan for {_day_text(shown)}" if shown and shown != today else "Play today"
    return (f'{old}<p class="muted">{_day_text(today)}, as of {"your login of " + e(day.login_text) if day.login else "an unknown login"}.</p>'
            + counts + _part("play", title, play) + others + _part("ends", "Ends soon", ends)
            + _part("upgrade", "Upgrade now", _upgrade(app, name, now))
            + _resets(app, day.reset, now, claims) + _tech(day, doc, lines))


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


def runner_note(root, name):
    """The paragraph on the state of the daily runner, from the `<name>-run.json` that `scripts/daily.py` writes; "" without one that
    can be used."""
    try:
        with open(Path(root) / f"{name}-run.json", encoding="utf-8") as f:
            doc = json.load(f)
        if doc["version"] != 1:
            return ""
        if doc["state"] != "stopped" and doc["pid"] is not None and _gone(root, name):  # `once` ends without a pid
            doc = {**doc, "state": "stopped", "fix": f"scripts/daily.py --acct {name} run --detach",
                   "text": f"the runner is gone and left no word. It was {doc['state']}: {doc['text']}"}
        said = f"{RUNNER[doc['state']]} since {levels.ms_text(doc['since'])}{', run ' + doc['run'] if doc.get('run') else ''}: {doc['text']}."
        login = doc["login"]["text"] if doc.get("login") else ""
        said, fix, login = (CJK.sub("?", text) for text in (said, doc.get("fix") or "", login))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError, RecursionError):
        return ""
    return (f'<p class="{"banner" if doc["state"] in ("stopped", "no-answer") else "muted"}" data-runner="{doc["state"]}">{e(said)}'
            + (f" Try: <code>{e(fix)}</code>." if fix else "") + (f" Last login: {e(login)}." if login else "") + "</p>")


def today_page(app):
    name = str(getattr(app.site, "name", None) or "")
    doc, why = load(getattr(app, "today_root", None), name)
    body = None
    if doc is not None:
        try:
            body = CSS + runner_note(app.today_root, name) + _body(app, name, doc, modes_pages._now(app))
        except Exception as err:  # noqa: BLE001 - whatever a sheet file can cause
            why = f"a sheet that cannot be drawn ({type(err).__name__})"
    if body is None:
        print(f"web: no day sheet: {why}", file=sys.stderr)
        body = f"<p>There is no sheet for today to show. Run <code>{e(_command(name))}</code>.</p>"
    note = modes_pages.refresh_note(app, name)  # asking starts the refresh; it says that the page updates by itself
    return pages.layout(TITLE, modes_pages._live(note[0] + body, 4 if note[1] else modes_pages.REFRESH_SECONDS, pages.hosted(app)), app.banners)
