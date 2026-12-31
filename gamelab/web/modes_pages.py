"""The documents of `/modes`, `/modes/<account>` and `/modes/<account>/<result>` (WEB-12): the saved game-mode results and the lineup to copy.

Why: the page is read beside the game, while a search may still run, and the best lineup is copied into the game by
hand. `gamelab.web.modes` lists and reads `WORK/modes/<account>/*.json` on every request. `modes_doc` and `result_doc`
return the facts of a page as a document of `gamelab.web.ui.render`, plain data with state words of the lists below, which
`webui/src/pages/Modes.jsx` and `ModeResult.jsx` draw. The names, portraits and artifact icons are the stage page's
(`pages.names_of`, `pages._tile`, `art.url`). No HTML is written here.

Words: every word outside the closed `Details` fold is one a player knows. Names come from the cache
(the `mode_names` meta key, built from the configs by `tools.web build`: Dream Realm bosses and levels, Dream Hunt bosses, tower
names and floors; unit names from the names table); an id with no name says "name not known yet", and the id goes inside
`Details`, with the file name, the group, the standard level, the seeds and the rest of what only a maintainer needs.

The URL never reaches the file system: `/modes/<account>/<result>` is looked up in the folder listing
(`modes.accounts`, `modes.files`), and only a name found there is opened, from the listing's own path.

Refresh (every 30 s): `static/live.js` fetches the same URL, swaps the content of `#live` when it changed, and puts
the scroll position and the open `<details>` back. `/modes` has the rows and pictures of one mode at a time, so that this is small.
It is a same-origin script and fetch, so the page's CSP (`default-src 'self'; script-src 'self'`) allows it; a `<meta refresh>` would
reload and lose the scroll position.
"""
import datetime
import json
import re
import time
from collections import Counter
from urllib.parse import quote

from gamelab.web import art, board, extra_units, mode_cards, modes, pages, upgrades

REFRESH_SECONDS = 30
UNKNOWN = extra_units.UNKNOWN
CHANGED = "Something this team uses has changed since its test; it may still win."
MAYBE = "Something this team uses may have changed since its test; it may still win."
NO_WIN = "No winning team yet."
STANDING = ("best", "past", "nowin", "other")  # the best of its kind, of a week that is over, of teams that won nothing, or none of these
FRESH = ("current", "older", "unknown")  # `gamelab.web.today.age`: whether what the team takes into a battle has changed since its test
WEEK = ("now", "past", "unknown")


def _when(ts):
    if ts is None:
        return "unknown"
    return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _login_text(ms):
    from gamelab.web import levels
    return levels.ms_text(ms)


def _root(app):
    return getattr(app, "modes_root", None)


def _account_label(name):
    """The words of `home._label`; an account without a label of its own is told by its number."""
    m = re.fullmatch(r"acct(\d+)", name or "")
    return {1: "Main account", 2: "Second account"}.get(int(m.group(1)), f"Account {int(m.group(1))}") if m else str(name)


def _day(ms):
    """`31 Dec` of a time in ms, None for None."""
    at = None if ms is None else datetime.datetime.fromtimestamp(ms / 1000, datetime.timezone.utc)
    return at and f"{at.day} {pages.MONTHS[at.month - 1]}"


# ---- names from the cache
def names_doc(app):
    """The `mode_names` meta key as a dict ({} when the cache has none or it does not parse)."""
    try:
        row = app.db.execute("SELECT value FROM meta WHERE key='mode_names'").fetchone()
        doc = json.loads(row[0]) if row else {}
        return doc if isinstance(doc, dict) else {}
    except Exception:  # a cache without the key or the table: every name is "not known yet"
        return {}


def _unit_name(app, tid):
    row = pages.names_of(app.db, "unit", [tid]).get(tid)
    return pages.tile_name({tid: row}, tid) if row else None


def mode_label(doc, key):
    return (doc.get("modes") or {}).get(key) or modes.LABEL.get(key, "Unknown mode")


def boss_label(app, doc, boss):
    """`<boss name>, Endless` / `..., level 5` for a Dream Realm boss id; None when the cache does not know it."""
    row = (doc.get("realm") or {}).get(str(boss))
    if not isinstance(row, dict):
        return None
    name = row.get("name") or (_unit_name(app, row["unit"]) if isinstance(row.get("unit"), int) and row["unit"] else None)
    if not name:
        return None
    level = (doc.get("endless") or "Endless") if row.get("endless") else f"level {row.get('level')}"
    return f"{name}, {level}"


def hunt_bosses(app, doc, group):
    """The boss name of each field of a Dream Hunt week (None where the cache does not know it); [] for an unknown week."""
    units = (doc.get("hunt") or {}).get(str(group))
    if not isinstance(units, list):
        return []
    return [(_unit_name(app, u) if isinstance(u, int) and u else None) for u in units]


def tower_floor(doc, kind, sid):
    """(tower name, floor number, days open) of a tower stage id, or None when no tower range of that kind holds it."""
    for t in doc.get("towers") or []:
        if isinstance(sid, int) and t.get("kind") == kind and t["lo"] <= sid <= t["hi"] and t.get("name"):
            return t["name"], t["floor0"] + sid - t["lo"], t.get("open") or ""
    return None


def _floors_text(floors):
    floors = sorted(set(floors))
    if len(floors) == 1:
        return f"floor {floors[0]}"
    if floors == list(range(floors[0], floors[-1] + 1)):
        return f"floors {floors[0]} to {floors[-1]}"
    return "floors " + ", ".join(str(f) for f in floors)


def _stage_ids(res):
    out = []
    for t in res["teams"]:
        if isinstance(t.get("stage"), int):
            out.append(t["stage"])
    return out


def group_level(doc, mode, stage):
    """`level 2` of a Heroic Gauntlet battle group; `UNKNOWN` for one the cache does not have (its number is in Details) and
    for Battle Drills, whose strongholds the cache does not name."""
    level = (doc.get("gauntlet") or {}).get(str(stage)) if mode == "heroic-gauntlet" else None
    return f"level {level}" if isinstance(level, int) else UNKNOWN


def lord_boss(app, teams):
    """The Primal Lord boss's name, from the unit id its result file saved (`boss_unit`, in every team of the file); None
    for a file without it and for a unit the names table lacks. The cache has no table from this mode's boss id to a unit."""
    unit = next((t.get("boss_unit") for t in teams if t.get("boss_unit")), None)
    return _unit_name(app, unit) if unit else None


def heading(app, doc, res, variant=None):
    """The title of a result in player words: `Legend Trial: <tower name>, floor 12`, `Dream Realm: <boss name>,
    Endless`, `Dream Hunt: <five boss names>`."""
    mode = res["mode"]
    label = mode_label(doc, mode)
    if mode == "dream-hunt":
        names = [n or UNKNOWN for n in hunt_bosses(app, doc, res["group"])]
        text = f"{label}: {', '.join(names)}" if names else f"{label}: {UNKNOWN}"
    elif mode == "dream-realm":
        got = []
        for t in res["teams"]:
            got.append(boss_label(app, doc, t.get("stage")) or UNKNOWN)
        text = f"{label}: {'; '.join(dict.fromkeys(got))}" if got else f"{label}: {UNKNOWN}"
    elif mode == "primal-lord":  # the ids are in Details
        text = f"{label}: {lord_boss(app, res['teams']) or UNKNOWN}"
    elif mode == "stellar-ascent":
        text = f"{label}: {'; '.join(t['place'] for t in res['teams']) or UNKNOWN}"
    elif mode in modes.TOWERS:
        found, miss = {}, False
        for sid in _stage_ids(res):
            got = tower_floor(doc, mode, sid)
            if got:
                found.setdefault(got[0], []).append(got[1])
            else:
                miss = True
        parts = [f"{name}, {_floors_text(fl)}" for name, fl in found.items()]
        if miss or not parts:
            parts.append(UNKNOWN)
        text = f"{label}: {'; '.join(parts)}"
    elif mode in modes.VALUED:
        text = f"{label}: {', '.join(group_level(doc, mode, t.get('stage')) for t in res['teams'])}"
    else:
        text = label
    if variant is not None and mode in ("dream-hunt", "dream-realm", "primal-lord") and len(res["variants"]) > 1:
        text += " (improved team)" if variant["which"] == "teams" else " (starting team)"
    return text


def _entry_heading(app, doc, entry):
    r = entry["res"]
    v = dict(r, teams=entry["variant"]["teams"])
    return heading(app, doc, v, entry["variant"])


def _team_title(app, doc, res, team):
    """The pill over one team: the boss of a field, the boss, or the tower and floor."""
    mode = res["mode"]
    if mode == "dream-hunt":
        names = hunt_bosses(app, doc, res["group"])
        f = team.get("field")
        boss = names[f - 1] if isinstance(f, int) and 0 < f <= len(names) else None
        return f"Field {f}: {boss or UNKNOWN}"
    if mode == "dream-realm":
        return boss_label(app, doc, team.get("stage")) or f"{mode_label(doc, mode)}: {UNKNOWN}"
    if mode == "primal-lord":
        return f"{mode_label(doc, mode)}: {lord_boss(app, [team]) or UNKNOWN}"
    if mode == "stellar-ascent":
        return f"{mode_label(doc, mode)}: {team['place']}"
    if mode in modes.TOWERS:
        got = tower_floor(doc, mode, team.get("stage"))
        return f"{got[0]}, floor {got[1]}" if got else f"{mode_label(doc, mode)}: {UNKNOWN}"
    if mode in modes.VALUED:
        return f"{mode_label(doc, mode)}: {group_level(doc, mode, team.get('stage'))}"
    return mode_label(doc, mode)


# ---- text of results
def _newest_result_login(app, account, results):
    """The newest login time of the account: the files' own, and the cache's when the cache is this account's."""
    newest = modes.newest_result_login(results)
    try:
        meta = dict(app.db.execute("SELECT key, value FROM meta WHERE key IN ('account_name', 'account_login_ms')"))
        if meta.get("account_name") == account and str(meta.get("account_login_ms", "")).isdigit():
            newest = max(newest or 0, int(meta["account_login_ms"]))
    except Exception:  # a cache without a meta table: the files' own times stand
        pass
    return newest


def _link(res):
    return f'/modes/{quote(res["account"], safe="")}/{quote(res["name"], safe="")}'


def _account_link(names, account):
    """The address of an account's list; the first one's is `/modes`."""
    return "/modes" if account == names[0] else f"/modes/{quote(account, safe='')}"


def _now(app):
    return int(getattr(app, "modes_now", None) or time.time())


def _updating(app, account):
    """`_refresh_state` as the pages of Modes show it: `state` and `text`, or None."""
    got = _refresh_state(app, account)
    return got and {k: got[k] for k in ("state", "text")}


def _refresh_state(app, account):
    """What the page says about the automatic roster refresh of `account`: {`state`: `running` or `failed`, `text`: the
    sentence, `error`: why it failed or None}, or None for nothing. Asking starts the refresh when a newer login is in the saved sessions."""
    ref = getattr(app, "refresher", None)
    if ref is None:
        return None
    try:
        meta = dict(app.db.execute("SELECT key, value FROM meta WHERE key IN ('account_name', 'account_login_ms')"))
        ms = meta.get("account_login_ms")
        got = ref.status(account, meta.get("account_name"), int(ms) if str(ms).isdigit() else None)
    except Exception:  # noqa: BLE001 - a page never breaks for the refresh
        return None
    if got["state"] not in ("running", "failed"):
        return None
    return {"state": got["state"], "error": str(got["error"]) if got["state"] == "failed" else None, "text": "Updating your heroes from your latest login. This page updates by itself." if got["state"] == "running" else
            f"Your heroes could not be updated from your latest login: {got['error']}."}


def _roster(app, account, newest=None):
    """(roster dict or None, text, detail): the roster file of `tools.web roster`, else the cache's newest login when the cache
    is this account's (its hired heroes are not known there), else None. `text` is the sentence a player reads (it names the
    login the roster is from and warns when the account has a newer login, `newest`, in ms); `detail` says how to refresh it."""
    root = _root(app)
    roster = modes.read_roster(root, account) if root else None
    cmd = f"tools.web roster --acct {account} CAPTURES..."
    if roster:
        at = roster.get("login_ms")
        text = f"Your heroes and hires are checked against your roster as of {f'your login of {_day(at)}' if at else 'an unknown login'}."
        return roster, text, f"Roster file of the newest login; refresh with `{cmd}`."
    try:
        meta = dict(app.db.execute("SELECT key, value FROM meta WHERE key IN ('account_name', 'account_levels')"))
        if meta.get("account_name") == account and meta.get("account_levels"):
            doc = json.loads(meta["account_levels"])
            last = doc["logins"][-1]
            heroes = {int(t) for t in doc["rosters"][last["roster"]]}
            return ({"heroes": heroes, "hired": {}, "hire_days": None, "login_ms": last.get("ms"), "source": "the cache"},
                    f"Your heroes are checked against your roster as of your login of {_day(last.get('ms')) or 'an unknown day'}; hired heroes are not checked.",
                    f"The site cache's newest login; run `{cmd}` to check hires.")
    except Exception:  # an unreadable cache entry: no check
        pass
    return None, "Your roster has not been read yet, so heroes are not checked against it.", f"No roster for this account: run `{cmd}`."


def _who(app, ids):
    names = pages.names_of(app.db, "unit", list(ids))
    return {t: (pages.tile_name(names, t) or "a hero (name not known yet)") for t in ids}


def _problem_text(app, plist):
    text = {"crystal": modes.CRYSTAL_TEXT, "squares": modes.SQUARES_TEXT}
    marks = [text[kind][0].upper() + text[kind][1:] + "." for kind, _ in plist if kind in text]
    plist = [(kind, h) for kind, h in plist if kind not in text]
    if not plist:
        return " ".join(dict.fromkeys(marks))
    who = _who(app, [h for _, h in plist])
    return " ".join([*dict.fromkeys(marks), "Can't be played: " + "; ".join(
        f"{who[h]} is hired and the hire has run out" if kind == "expired" else f"{who[h]} is not on your roster"
        for kind, h in plist) + "."])


def _why_text(app, obj):
    """The note column of a listed result, in a player's words."""
    why = obj.get("why")
    if not why:
        return ""
    code = why[0]
    if code == "noscore":
        return "No result saved for this team."
    if code == "problems":
        return _problem_text(app, obj.get("problem_list") or [])
    if code == "beaten":
        return "A better result is listed above."
    if code == "unchecked":
        return ("Not yet checked on fresh test battles, unlike the best team." +
                (" It looks better on its own battles, so it is worth checking." if why[1] else ""))
    if code == "nostage":
        return "No result in this file."
    return "This file could not be read."


def _stages(res, which):
    """The variants of one kind of a result; a file with several groups (or bosses) has one of a kind for each."""
    return [v for v in res["variants"] if v["which"] == which]


def _variant_href(res, var):
    """The page that draws `var`: the kind of team when it is the start team, the group when the file has several."""
    query = ["team=start"] if var["which"] == "start" else []
    if len(_stages(res, var["which"])) > 1:
        query.append(f"stage={var['teams'][0].get('stage')}")
    return _link(res) + ("?" + "&".join(query) if query else "")


def _read(app, account, results=None):
    """(results, newest login in ms or None, `fresh`, `week_of`) of an account by its day sheet, as `/today` reads them. `fresh(res, teams)`
    is (one of `FRESH`, what the note says) by `/today`'s own rule: a login alone makes no team old. `results`: those of `modes.read_all`, when the caller has them."""
    from gamelab.web import today  # it imports this module
    sheet = today.load(getattr(app, "today_root", None), account)[0] or {}
    login = sheet.get("newest_login") if type(sheet.get("newest_login")) is int else 0
    results, newest = (results, login * 1000) if results is not None else today.read_results(_root(app), account, login, today.since_block(sheet))
    newest = max(newest, _newest_result_login(app, account, results) or 0)
    since = today.since_block(sheet, newest)

    def fresh(res, teams):
        if not newest or res["mode"] == "dream-hunt":  # no login is known; standard levels
            return "current" if newest or res["mode"] == "dream-hunt" else "unknown", ""
        state = {today.NEW: "current", today.OLD: "older", today.UNKNOWN: "unknown"}[today.age(res, newest, since, teams)]
        # without the sheet, the login or the artifact nothing says that a change was one of this team's
        sure = since is not None and res["login_ms"] is not None and all(t["artifact"] is not None for t in teams)
        return state, "" if state == "current" else CHANGED if sure else MAYBE
    return results, newest or None, fresh, lambda res: _week(sheet, res, _now(app))


def _week(sheet, res, now):
    """The week of a Dream Hunt result, None for another mode: {`state`: one of `WEEK`, `number`, `of`}. The day sheet names the group of today's
    week; every group it does not hold is over. shortcut: so is a week made ahead of its time, until the cache numbers the weeks."""
    if res["mode"] != "dream-hunt":
        return None
    rows = sheet.get("rows") if isinstance(sheet.get("rows"), list) else []
    rows = [r for r in rows if isinstance(r, dict) and r.get("mode") == "dream-hunt" and modes.one_int(r.get("group")) is not None]
    date = datetime.datetime.fromtimestamp(now, datetime.timezone.utc).date().isoformat()
    mine = next((r for r in rows if r.get("date") == date), None)
    out = {"state": "unknown", "number": None, "of": None}
    if mine is None or res["group"] is None:
        return out
    if res["group"] == mine["group"]:
        return {"state": "now", "number": modes.one_int(mine.get("week")), "of": modes.one_int(mine.get("weeks"))}
    return out if any(r["group"] == res["group"] for r in rows) else {**out, "state": "past"}


def _in_week(title, label, week):
    """`title`, which begins with the mode's `label`, with the week in it."""
    if week is None or week["state"] == "unknown":
        return title
    words = "a past week" if week["state"] == "past" else f"week {week['number']} of {week['of']}" if week["number"] and week["of"] else "this week"
    return f"{label}, {words}{title.removeprefix(label)}"


def _standing(x, week):
    """One of `STANDING` for a result or an entry of `modes.classify`, whose `best` only says that no other one is better."""
    if not x["best"]:
        return "other"
    if x["mode"] in (*modes.TOWERS, "dream-hunt") and x["score"] and not x["score"][0]:  # battles won, bosses beaten
        return "nowin"
    return "past" if week and week["state"] == "past" else "best"


def _condition(variant):
    """What a Primal Lord team was tested under beside the boss, which is what makes two best teams of one boss; None when not known."""
    share = variant["gkey"][2] if variant and variant["mode"] == "primal-lord" else None
    return None if share is None else f"with the boss at {share * 100:g}% of its health"


def _row_doc(app, doc, x, fresh, other=False, week_of=lambda res: None):
    """One row of a list of results: `x` is a result file or an entry of `modes.classify` (one team of one or several files). `standing`
    is one of `STANDING`, `fresh` one of `FRESH`; `floors` is None but in `_group_doc`."""
    entry = "sig" in x
    res, teams = (x["res"], x["variant"]["teams"]) if entry else (x, x["teams"])
    state, sentence = fresh(res, teams)
    week = week_of(res)
    standing = _standing(x, week)
    why = NO_WIN if other and standing == "nowin" else _why_text(app, x) if other else ""
    if entry:
        n = len(x["sources"]) - 1
        notes = [why, sentence, f"The same team is in {n} other saved result{'s' if n > 1 else ''}." if n else ""]
        name, href, title, text = x["source"][0][:-5], _variant_href(res, x["variant"]), _entry_heading(app, doc, x), x["score_text"]
    else:
        notes = [sentence, why]
        name, href, title, text = res["name"] or "", _link(res), heading(app, doc, res), result_words(app, res) or res["score_text"]
    return {"result": name, "href": href, "title": _in_week(title, mode_label(doc, res["mode"]), week),
            "condition": _condition(x["variant"]) if entry else None, "floors": None, "teams": _portraits(app, teams), "text": text or "no score", "score": _score(text),
            "notes": [n for n in notes if n], "standing": standing, "fresh": state, "week": week,
            "played": _day(res["login_ms"])}


# ---- floors of one tower where one formation won every test battle: one row (WEB-12 A), the passed ones in a fold
def _tower_of(doc, mode, sid):
    """(name, floor, tower id, season) of a tower stage id, or None; the season is that of a Legend Trial range, None for Dura."""
    for t in doc.get("towers") or []:
        if isinstance(sid, int) and t.get("kind") == mode and t["lo"] <= sid <= t["hi"] and t.get("name"):
            return t["name"], t["floor0"] + sid - t["lo"], t.get("tid"), t.get("season")
    return None


def recovered(app, res, team):
    """(team, note): a result saved without squares (`slots` None) with the squares, pet and artifact of its stored winning
    battles (gamelab/web/battle_facts.py) when every one of them agrees on one arrangement and one artifact; else the team
    unchanged and None. The artifact is taken only when the file did not name one."""
    facts = getattr(app, "facts", None)
    if facts is None or team.get("slots") is not None or res.get("mode") not in modes.TOWERS:
        return team, None
    g = facts.get(res, team)
    if not g or not g.get("arr") or not g.get("art"):
        return team, None
    by = {u[1]: u[2] for u in g["arr"] if u[0] == "hero"}
    if set(by) != set(team["heroes"]) or len(by) != len(team["heroes"]):
        return team, None
    subs = [u[2] for u in g["arr"] if u[0] == "sub"]
    pets = [(u[1], u[2]) for u in g["arr"] if u[0] == "pet"]
    new = dict(team, slots=[by[h] for h in team["heroes"]] + subs, pets=pets, pets_rule=False)
    if team.get("artifact") is None:  # an id of 0 or null: the battles were played without one
        new.update(artifact=g["art"][0] or 0, artifact_level=g["art"][1], template_artifact=False)
    return new, f"Squares, pet and artifact are from the {g['n']} stored winning battles of this team on this floor, which all agree."


STARTS_COMMAND = ".venv/bin/python -m tools.starts"
FIELDS_COMMAND = ".venv/bin/python -m tools.web build --part stages"


def _starts(app):
    """The side file of `tools.starts` beside the modes folder (`WORK/web`), read again when it changes."""
    root = _root(app)
    path = root.parent / "web" / modes.STARTS_FILE if root else None
    try:
        stamp = (str(path), path.stat().st_mtime_ns)
    except (OSError, AttributeError):
        return {}
    got = getattr(app, "mode_starts", None)
    if got is None or got[0] != stamp:
        got = app.mode_starts = (stamp, modes.read_starts(path))
    return got[1]


def played(app, res, team):
    """(team, sentence): the team with what it was played on (WEB-14): `slots`, `pets`, `artifact` and `cells` (the field's own
    squares) from the first source that has them: the file, its stored battles (`recovered`; they hold no cells), the side
    file of `tools.starts`. `source` is `file`, `battles`, `starts` or None (squares not known), `why` the reason that
    something is not known, and the sentence says where they are from."""
    start = team.get("start") or {}
    own = team.get("slots") is not None
    new, sentence = recovered(app, res, team)
    side = modes.derived_start(_starts(app), res, team)
    new = dict(new, cells=start.get("cells") or side.get("cells"), why=side.get("why"),
               source="file" if own else "battles" if sentence else None)
    if new["source"] is None and "slots" in side:
        new.update(slots=side["slots"], pets=side["pets"], pets_rule=False, source="starts")
    worked_out = "worked out from the formation this result started from"
    art = new["source"]
    if new.get("artifact") is None and new.get("template_artifact"):
        got, art = (start["artifact"], "file") if start.get("artifact") else (side.get("artifact"), "starts")
        if got:
            new.update(artifact=got[0], artifact_level=got[1])
        else:
            art = None
    if new["why"] is None and start and new["slots"] is None:
        new["why"] = "the team was played on the squares of a record, and the file does not say which"
    if new["why"] is None:
        new["why"] = "no answer for this file as it is now"
    what = "squares and pet" if new["pets"] else "squares"
    if new["source"] in ("file", "starts"):
        how = {"file": "as saved in this result", "starts": worked_out}
        if art == new["source"]:
            what = "squares, pet and artifact" if new["pets"] else "squares and artifact"
        sentence = f"The {what} are {how[new['source']]}" + (
            f"; the artifact is {how[art]}." if art not in (None, new["source"]) else ".")
    return new, sentence


def _field_squares(app, team):
    """{square: cell} the team stood on: the result's own field, else the cache's stage set when the cache says that this field
    has it (`build.read_stage_fields`, from the pack's config). A mode does not settle it: Dream Realm has bosses on a smaller
    field. None: not known."""
    if team.get("cells"):
        return team["cells"]
    same = (getattr(app, "stage_fields", None) or {}).get(str(team.get("group"))) or ()
    if not app.squares or (team.get("field") or 1) not in same:
        return None
    return {str(k): tuple(v) for k, v in app.squares.items()}


def lacks(app, res, team, subs_of):
    """What the page of a `played` team cannot show, in order: `squares`, `board`, `units`, `pet`, `artifact`."""
    if team["slots"] is None:
        return ["squares"]
    units, _notes, _tech = _units(app, team, subs_of)
    squares = _field_squares(app, team)
    out = []
    if squares is None or any(str(s) not in squares for _k, _t, s, _p in units if s is not None):
        out.append("board")
    if any(k == "extra" or s is None for k, _t, s, _p in units):
        out.append("units")
    if mode_cards.pets_fit(app, team.get("rule"), units, res["std_level"]) is False:
        out.append("pet")
    if team["artifact"] is None:
        out.append("artifact")
    return out


def count_played(app):
    """The `mode results:` lines of `tools.web cards` (WEB-14): of the results with a best team, those whose page has
    every part (the pet is held against the rule, the rest only has to be there), and those whose squares no source gives.
    Draws nothing."""
    root, subs_of = _root(app), _subs(app)
    full, total, source, why = 0, 0, Counter(), Counter()
    for account in modes.accounts(root) if root else []:
        results = modes.read_all(root, account)
        roster, _, _ = _roster(app, account)
        entries = modes.classify(results, roster, _now(app))
        best = [(r, r["teams"]) for r in results if r["best"]] + [(x["res"], x["variant"]["teams"]) for x in entries if x["best"]]
        for res, teams in best:
            total += 1
            teams = [played(app, res, t)[0] for t in teams]
            missing = [(what, t) for t in teams for what in lacks(app, res, t, subs_of)]
            full += not missing
            unknown = next((t for what, t in missing if what == "squares"), None)
            source[None if unknown else next((s for s in ("starts", "battles") if s in [t["source"] for t in teams]), "file")] += 1
            if unknown:
                why[f"not known: {{}} x {unknown['why']}"] += 1
            elif missing:
                why["shown without the " + ", ".join(dict.fromkeys(what for what, _ in missing)) + ": {}"] += 1
    return [f"mode results: {full} of {total} results with a best team have every part on the page: squares, board, extra units, "
            f"artifact, and no pet the rule contradicts; not known {source[None]}",
            f"  squares from the file itself {source['file']}, stored battles {source['battles']}, tools.starts {source['starts']}",
            *(f"  {text.format(n)}" for text, n in sorted(why.items()))]


def result_words(app, res, team=None):
    """The headline of a tower or Union Campaign result without damage ("won N of M test battles, average winning battle
    X s"; the time only when the stored battles are known), for one team or the whole file; None for the other modes, which
    keep their own text. The damage goes to Details (`_damage_detail`)."""
    if res.get("mode") not in modes.TOWERS:
        return None
    if team is not None:
        base = team.get("plain")
        facts = getattr(app, "facts", None)
        g = facts.get(res, team) if facts is not None else None
        return base and (base + (f", average winning battle {g['avg']:.1f} s" if g and g.get("n") else ""))
    base = res.get("score_plain")
    took = time_text(app, res)
    return base and (base + (", " + took if took else ""))


def _won_all(team):
    """True when the team won every test battle of its floor, and the file does not call it unsure (`tools.floor_teams`: too few
    fresh battles)."""
    return bool(team.get("seeds")) and (team.get("wins") or 0) >= team["seeds"] and team.get("sure") is not False


def _formation(app, res):
    """What makes two floors one formation: who stands where, the pets and the artifact with its level, as `played` has them; None
    when the squares or the artifact are not known (then nothing says that it is the same one)."""
    t, _ = played(app, res, res["teams"][0])
    if t.get("slots") is None or t.get("artifact") is None:
        return None
    n, pets = len(t["heroes"]), sorted(tuple(p) for p in t.get("pets") or ())
    subs = sorted(s for s in t["slots"][n:] if s not in [q for _tid, q in pets])  # the sources differ in whether the pets' squares are in `slots` too
    return tuple(sorted(zip(t["heroes"], t["slots"]))), tuple(subs), tuple(pets), t["artifact"], t.get("artifact_level")


def same_team_note(app, doc, res, results, roster):
    """For a floor whose row is a run of floors: "The same team won every test battle on floors A to B."; None otherwise."""
    mode = res.get("mode")
    if mode not in ("legend-trial", "dura") or len(res["teams"]) != 1 or not res.get("best"):
        return None
    cands = [r for r in results if r["mode"] == mode and r["best"] and not r["error"] and "sig" not in r]
    _other, runs = _group_floors(app, doc, mode, cands, roster)
    for _passed, (kind, run) in runs:
        if kind == "group" and any(x[2]["file"] == res["file"] for x in run):
            return (f"The same team won every test battle on floors {run[0][1]} to {run[-1][1]} of {run[0][0]}. "
                    "The squares, pet and artifact are the same on all of them.")
    return None


def time_text(app, res):
    """"average winning battle 31.5 s" from the stored battles of the result's teams, or "" (no store, or a team not in it)."""
    facts = getattr(app, "facts", None)
    if facts is None or res.get("error"):
        return ""
    got = [facts.get(res, t) for t in res["teams"]]
    if not got or any(g is None or not g.get("n") for g in got):
        return ""
    n = sum(g["n"] for g in got)
    return f"average winning battle {sum(g['avg'] * g['n'] for g in got) / n:.1f} s"


def _group_floors(app, doc, mode, rows, roster):
    """([(kind, payload)] in display order, passed count): single-team result rows of a tower mode are folded into runs of
    neighbouring floors of one tower where one formation (`_formation`) won every test battle; each run is ("group",
    [(floor, res)...]). Any other floor is its own ("row", res) with its own count. `passed` is set per run (the whole run is at or below the finished floor of its tower in `roster`)."""
    prog = ((roster or {}).get("progress") or {}).get(mode) or {}
    levels = prog.get("levels") or {}
    single, other = [], []
    for r in rows:
        t = r["teams"][0] if len(r["teams"]) == 1 and not r["error"] and "sig" not in r else None
        at = _tower_of(doc, mode, t.get("stage")) if t else None
        if at:
            # progress belongs to the tower of the panel's own season (Legend Trial) or to the Dura tower id, never to a type alone
            same_season = mode != "legend-trial" or (at[3] is not None and at[3] == prog.get("season"))
            done = levels.get(str(at[2])) if at[2] is not None and same_season else None
            single.append((at[0], at[1], r, (at[0], _formation(app, r) if _won_all(t) else None,
                                             done is not None and at[1] <= done)))
        else:
            other.append(r)
    single.sort(key=lambda x: (x[0], x[1]))
    runs, cur = [], []
    for name, floor, r, k in single:
        if cur and k[1] is not None and cur[-1][3] == k and cur[-1][1] + 1 == floor:
            cur.append((name, floor, r, k))
        else:
            if cur:
                runs.append(cur)
            cur = [(name, floor, r, k)]
    if cur:
        runs.append(cur)
    out = []
    for run in runs:
        passed = run[0][3][2]
        out.append((passed, ("group", run) if len(run) > 1 else ("row", run[0][2])))
    return other, out


SCORE = re.compile(r"(won )?([0-9][0-9.,]*(?: of [0-9]+)?)( [^()]+?)?( \(.+)?")  # `won 3 of 3 test battles`, `12 billion damage (average of 10 fresh test battles)`


def _score(text):
    """A result's words in the pieces that a page draws in their own sizes; joined they are the text. None when it holds no such number."""
    got = SCORE.fullmatch(text or "")
    return got and dict(zip(("before", "value", "unit", "note"), got.groups()))


def _tiles(app, heroes):
    """The heroes of a row: [{`id`, `name`, `face` (the portrait's address or None)}]."""
    names = pages.names_of(app.db, "unit", list(heroes))
    root, amap = getattr(app, "art_root", None), getattr(app, "art", None)
    return [{"id": int(t), "name": pages.tile_name(names, t) or "a hero", "face": (art.url(amap, root, "unit", t) or None) if amap else None}
            for t in heroes]


def _hero_lists(teams):
    """The distinct hero lists of `teams` in order: the same heroes in another order are one list, an unreadable team is none."""
    out = {}
    for t in teams:
        if t.get("heroes"):
            out.setdefault(tuple(sorted(t["heroes"])), t["heroes"])
    return list(out.values())


def _portraits(app, teams):
    """The heroes of a listed row (WEB-14): one line per distinct hero list of its teams."""
    return [_tiles(app, heroes) for heroes in _hero_lists(teams)]


def _not_simulated(doc, best, nowin, rest):
    """[{`name`, `state`}] of each tower of Dura's Trials with no row among the `best` results (the passed floors are among them):
    one of `nowin` has a team that can be played and won no battle, one with a result in `rest` was simulated and has none that can be
    played now (`unplayable`), the others are `unsimulated`."""
    seen, lost, other = ({at[0] for r in rows for t in r["teams"] if (at := tower_floor(doc, "dura", t.get("stage")))}
                         for rows in (best, nowin, rest))
    names = dict.fromkeys(t["name"] for t in doc.get("towers") or [] if t.get("kind") == "dura" and t.get("name"))
    return [{"name": n, "state": "nowin" if n in lost else "unplayable" if n in other else "unsimulated"} for n in names if n not in seen]


def count_rows(app):
    """([line], all of them?) for `tools.web cards` (WEB-14): the rows of the `/modes` page whose result has a readable team, and
    those that show the portraits of exactly that team (of a result with several, of one of its variants)."""
    root, doc = _root(app), names_doc(app)
    shown = total = 0
    for account in modes.accounts(root) if root else []:
        results = {r["name"]: r for r in modes.read_all(root, account)}
        for row in (r for m in _account_doc(app, doc, account)["modes"] for part in ROWS for r in m[part]):
            res = results.get(row["result"])
            want = [sorted(map(sorted, _hero_lists(teams))) for teams in
                    [res["teams"], *(v["teams"] for v in res["variants"])]] if res else []
            if not any(want):
                continue
            total += 1
            shown += sorted(sorted(t["id"] for t in team) for team in row["teams"]) in want
    return [f"mode rows: {shown} of {total} result rows with a team show its portraits"], shown == total


def _group_doc(app, run, fresh):
    """`_row_doc` of a run of floors (`_group_floors`), which is one team: the first floor's file, `floors` the first and the last."""
    name, first, last = run[0][0], run[0][1], run[-1][1]
    res0 = run[0][2]
    seeds = {x[2]["teams"][0]["seeds"] for x in run}  # every one of them won (`_group_floors`)
    result = (f"one team, {min(seeds):g} of {min(seeds):g} test battles on every floor" if len(seeds) == 1 else
              f"one team, won every test battle on every floor ({min(seeds):g} to {max(seeds):g} a floor)")
    times = [time_text(app, x[2]) for x in run]
    notes = []
    if all(times):
        avgs = [float(t.split()[3]) for t in times]
        notes.append(f"average winning battle {sum(avgs) / len(avgs):.1f} s.")
    states = [(floor, *fresh(res, res["teams"])) for _name, floor, res, _k in run]
    old = [(floor, sentence) for floor, state, sentence in states if state != "current"]
    said = max((sentence for _floor, sentence in old), default="", key=lambda x: x == MAYBE)  # one floor that is not sure: none is said to be
    if said:
        notes.append(said if len(old) == len(run) else "Floors " + ", ".join(str(floor) for floor, _s in old) +
                     ": " + said[0].lower() + said[1:])
    return {**_row_doc(app, {}, res0, fresh), "title": f"{name}, floors {first} to {last}", "floors": [first, last], "text": result, "score": _score(result), "notes": notes,
            "fresh": next((s for s in ("older", "unknown") if s in [state for _f, state, _s in states]), "current")}


def _tower_rows(app, doc, key, best, roster, fresh):
    """(rows, passed rows, number of passed floors, the row of the highest floor not passed) of a tower mode's best results: a run of
    floors is one row."""
    other, runs = _group_floors(app, doc, key, best, roster)
    rows = [(p, x[-1][1] if kind == "group" else tower_floor(doc, key, x["teams"][0]["stage"])[1],
             _group_doc(app, x, fresh) if kind == "group" else _row_doc(app, doc, x, fresh)) for p, (kind, x) in runs]
    passed = [r for p, _floor, r in rows if p]
    top = max(((floor, r) for p, floor, r in rows if not p), key=lambda x: x[0], default=(0, None))[1]
    return ([r for p, _floor, r in rows if not p] + [_row_doc(app, doc, r, fresh) for r in other], passed,
            sum(r["floors"][1] - r["floors"][0] + 1 if r["floors"] else 1 for r in passed), top)


def _tech_files(results):
    """The Details of an account: one row per file, with the facts only a maintainer needs. `href` is None for a file that cannot be used."""
    def text(v):
        return "" if v is None else str(v)
    return [{"file": r["file"], "href": _link(r) if r["name"] and not r["error"] else None, "mode": text(r["mode"]), "group": text(r["group"]),
             "std_level": text(r["std_level"]), "role": text(r["role"]), "why": str(r["reason"] or r["error"] or ""), "saved": _when(r["mtime"])}
            for r in sorted(results, key=lambda r: r["file"])]


ROWS = ("best", "passed", "past", "other")  # the lists of rows of a mode


def _mode_doc(app, doc, key, rows, roster, fresh, week_of):
    """One mode of an account: its `ROWS`, `top` (the one of `best` that the list of modes shows: of a tower the highest floor, else the newest),
    `none` (why `best` is empty: `passed`, `nowin`, `past` or `unplayable`) and the `towers` without a best result. `past` has the best team of each week that is over; a team that won no battle is in `other`, whatever else there is."""
    when = lambda x: -((x["res"]["mtime"] if "sig" in x else x["mtime"]) or 0)  # noqa: E731
    of = {s: [] for s in STANDING}
    for x in sorted(rows, key=when):
        of[_standing(x, week_of(x["res"] if "sig" in x else x))].append(x)
    best, rest = of["best"], sorted(of["nowin"] + of["other"], key=when)
    if key in ("legend-trial", "dura"):
        live, passed, floors, top = _tower_rows(app, doc, key, best, roster, fresh)
    else:
        live, passed, floors, top = [_row_doc(app, doc, x, fresh, week_of=week_of) for x in best], [], 0, None
    none = "passed" if passed else next((s for s in ("nowin", "past") if of[s]), "unplayable")
    return {"key": key, "label": mode_label(doc, key), "best": live, "top": top or (live[0] if live else None), "none": None if live else none,
            "passed": passed, "passed_floors": floors, "past": [_row_doc(app, doc, x, fresh, week_of=week_of) for x in of["past"]],
            "other": [_row_doc(app, doc, x, fresh, True, week_of) for x in rest],
            "towers": _not_simulated(doc, best, of["nowin"], of["other"]) if key == "dura" else []}


def _account_doc(app, doc, account):
    results, newest, fresh, week_of = _read(app, account)
    roster, roster_text, roster_tech = _roster(app, account, newest)
    entries = modes.classify(results, roster, _now(app))
    updating = _updating(app, account)
    if getattr(app, "facts", None) is not None:
        app.facts.ensure(results)  # the stored battles' times and squares, filled in the background
    of_mode = {key: [r for r in results if r["mode"] == key and not r["error"] and not r["variants"]] + [x for x in entries if x["mode"] == key]
               for key, _label in modes.MODES}
    login = (roster or {}).get("login_ms")
    aged = upgrades.fresh(app, [("team list", modes.newest_result_login(results), "Tested anew after a login, when the computer has time."),
                                ("hero list", login, "Read anew after a login, when this page is opened.")], _now(app), None, [("roster", roster_text)])  # no warning: the roster is refreshed by itself
    return {"id": account, "label": _account_label(account), "fresh": aged, "updating": updating,
            "modes": [_mode_doc(app, doc, key, rows, roster, fresh, week_of) for key, rows in of_mode.items() if rows],
            "details": {"roster": roster_tech, "files": _tech_files(results)}}


def _once(rows):
    """(the notes that every one of several `rows` has, the rows without them): a page says them once, over the list."""
    same = [n for n in rows[0]["notes"] if all(n in r["notes"] for r in rows)] if len(rows) > 1 else []
    return same, [{**r, "notes": [n for n in r["notes"] if n not in same]} for r in rows]


def modes_doc(app, query=None, account=None):
    """The document of `/modes`, one account (`account`, else the first), or None for one that is not listed. A mode is one line with its `top`;
    the one that `?mode=` names is `open` with all its rows, and only that has pictures. `details` has the files of the open mode, else those that no mode could use. `refresh`: the seconds between two looks,
    None on a hosted copy; `empty`: why there is no account."""
    root, doc = _root(app), names_doc(app)
    names = modes.accounts(root) if root else []
    if account is not None and account not in names:
        return None
    props = {"refresh": None if pages.hosted(app) else REFRESH_SECONDS, "account": None, "others": [], "modes": [], "open": None,
             "empty": "no-folder" if root is None else "not-set-up" if modes.registered(root) is None else None if names else "no-accounts"}
    page = {"page": "Modes", "title": "Modes", "banners": [], "props": props}
    if not names:
        return page
    name = account or names[0]
    acct = _account_doc(app, doc, name)
    key = (query or {}).get("mode", [""])[0]
    shown = next((m for m in acct["modes"] if m["key"] == key), None)
    if acct["updating"] and acct["updating"]["state"] == "running" and props["refresh"]:
        props["refresh"] = 4
    line = lambda m: {"key": m["key"], "label": m["label"], "href": f"{_account_link(names, name)}?mode={m['key']}", "none": m["none"],  # noqa: E731
                      "results": sum(len(m[part]) for part in ROWS),
                      "top": m["top"]}
    props.update(account=acct["label"], others=[{"label": _account_label(n), "href": _account_link(names, n)} for n in names if n != name], fresh=acct["fresh"],
                 updating=acct["updating"], modes=[line(m) for m in acct["modes"]],
                 details={"roster": acct["details"]["roster"], "folder": name,
                          "files": [f for f in acct["details"]["files"] if (f["href"] and f["mode"] == key if shown else not f["href"])]})
    if shown:
        lists = {part: dict(zip(("same", "rows"), _once(shown[part]))) for part in ROWS}
        props["open"] = {**{k: shown[k] for k in ("key", "label", "none", "passed_floors", "towers")}, "close": _account_link(names, name), **lists}
        page["title"] += f": {shown['label']}"
    if name != names[0]:
        page["title"] += f", {acct['label']}"
    return page


# ---- one result
def _pet_note(app, pets, std=0):
    """The sentence about the camp pet of a team without squares whose rule adds one (WEB-14): which pet fought, that none did
    (`pets` empty), or that one may have (None: neither the file nor the card tables can say)."""
    if pets is None:
        return "A camp pet (and its extra unit) may have fought too, on a square not saved; the file does not say."
    if not pets:
        return "No camp pet fought." if std else "No camp pet fought: the team has too few units of one faction."
    names = pages.names_of(app.db, "unit", list(pets))
    return f"The camp pet also fought, on a square not saved: {' and '.join(pages.plain_name(names, t) for t in pets)}."


def _units(app, team, subs_of, std=0):
    """([(kind, tid, slot, parent)], notes, tech) of one team: heroes, then the extra units, then pets.

    With saved squares: the first are the heroes', then each subordinate in hero order, the pets on their own squares. A
    subordinate with no square left is still listed (no square) and named in a note. Without squares (`played` found no
    source for them) the heroes and the subordinates the cache knows are listed with no square, and a rule that adds pets
    has the sentence of `_pet_note` (`std`: the battle's standard level, 0 for real levels)."""
    heroes, slots, notes, tech = team["heroes"], team["slots"], [], []
    subs = [(sub, h) for h in heroes for sub in subs_of.get(h, [])]
    who = _who(app, [t for t, _ in subs] + list(heroes))

    def label(t, parent):
        return extra_units.describe(t, who.get(parent), True)["name"]

    def sub_text(t, h):
        return f"{label(t, h)}"
    if slots is None:
        units = [("hero", t, None, None) for t in heroes] + [("sub", t, None, h) for t, h in subs]
        pets = mode_cards.rule_pets(app, team.get("rule"), units, std)  # None: the file's own pets stand
        if pets is None and team["pets"]:
            pets = [t for t, _s in team["pets"]]
        units += [("pet", t, None, None) for t in pets or ()] if team["pets"] else []
        unknown = "squares and the artifact" if team["artifact"] is None else "squares"
        notes.append(f"The {unknown} of this result are not known yet, so the board is not drawn.")
        tech.append("No picture: the squares are not known.")
        if subs:
            notes.append("Also fielded, on squares not saved: " + "; ".join(sub_text(t, h) for t, h in subs) + ".")
        if team.get("pets_rule") or team["pets"]:
            notes.append(_pet_note(app, pets, std))
        return units, notes, tech
    units = [("hero", t, slots[i] if i < len(slots) else None, None) for i, t in enumerate(heroes)]
    if len(slots) < len(heroes):
        tech.append(f"Only {len(slots)} squares are saved for {len(heroes)} heroes.")
    extra = list(slots[len(heroes):])
    pets = []
    for tid, slot in team["pets"]:
        if slot in extra:
            extra.remove(slot)
        pets.append(("pet", tid, slot, None))
    for slot in extra:
        if subs:
            tid, parent = subs.pop(0)
            units.append(("sub", tid, slot, parent))
        else:
            units.append(("extra", 0, slot, None))
            tech.append("A saved square beyond the heroes has no unit this site knows of: it is drawn as an extra unit.")
    for tid, parent in subs:
        units.append(("sub", tid, None, parent))
    if subs:
        notes.append("No square is saved for: " + "; ".join(sub_text(t, h) for t, h in subs) + ".")
    return units + pets, notes, tech


def _artifact(app, team):
    aid = team["artifact"]
    if aid is None and not team["template_artifact"]:
        return None
    if aid is None:
        return {"name": "artifact not known yet", "level": None, "icon": None, "template": False}
    if aid == 0:
        return {"name": "no artifact", "level": None, "icon": None, "template": False}
    row = pages.names_of(app.db, "artifact", [aid]).get(aid)
    amap, root = getattr(app, "art", None), getattr(app, "art_root", None)
    return {"name": row[0] if row and row[1] == "en" and row[0] else "an artifact (name not known yet)", "level": team["artifact_level"],
            "template": False, "icon": art.url(amap, root, "fairy", aid) if amap else None}


def _artifact_note(app, team):
    """The artifact by name and level, for the page's text (the picture's tab has no room to say what is not known)."""
    art = _artifact(app, team)
    if art is None:
        return None
    if team["artifact"] is None:  # without squares the first note of `_units` says it
        return "The artifact of this result is not known yet." if team["slots"] is not None else None
    if not team["artifact"]:
        return "No artifact was used."
    return f"Artifact: {art['name']}, " + ("level not saved." if art["level"] is None else f"level {art['level']}.")


def _position_word(a, b):
    """Where cell `a` stands against cell `b` on the picture (world x grows to the right, y up the screen)."""
    (ax, ay), (bx, by) = board.world(a), board.world(b)
    if abs(ax - bx) >= abs(ay - by) * 0.5:
        return "the left one", "the right one"
    return ("the upper one", "the lower one") if ay > by else ("the lower one", "the upper one")


def _boss_unit(doc, res, team):
    """The boss's unit id of a team's field or boss (None when the cache does not say), drawn in the card's enemy strip."""
    if res["mode"] == "dream-hunt":
        units = (doc.get("hunt") or {}).get(str(res["group"])) or []
        f = team.get("field")
        return units[f - 1] if isinstance(f, int) and 0 < f <= len(units) else None
    if res["mode"] == "dream-realm":
        row = (doc.get("realm") or {}).get(str(team.get("stage"))) or {}
        return row.get("unit") or None
    return None


def _boss_tile(app, doc, res, team):
    """{`name`, as the titles have it, and `face`} of that boss, or None without a name."""
    tid = _boss_unit(doc, res, team)
    name = tid and ((boss_label(app, doc, team.get("stage")) or "").rpartition(", ")[0] if res["mode"] == "dream-realm" else _unit_name(app, tid))
    return {"name": name, "face": _tiles(app, [tid])[0]["face"]} if name else None


def _picture(app, doc, res, team, units, tech, index):
    """The team as a design A picture: {`state`: `ready` or `drawing`, `url`: its address, None while it is drawn, `looks`: `mode_cards.looks`,
    `records`: whose records these are, when that is not the login the page names}, or None when no picture can be made for it (the reason goes to `tech`)."""
    if team["slots"] is None or any(k == "extra" for k, _t, _s, _p in units):
        return None
    try:
        card, _src = mode_cards.build_card(app, res["account"], team, units, _team_title(app, doc, res, team),
                                           (team.get("plain") if res["mode"] in modes.TOWERS and team.get("plain") else team["result"]) or "", _boss_unit(doc, res, team), std=int(res["std_level"] or 0),
                                           cells=_field_squares(app, team))
        state, url = mode_cards.picture(app, res["account"], card, f"{res['file']}|{team.get('variant') or ''}|{index}")  # the time is not in the picture
        line = mode_cards.tier_detail(app, int(res["std_level"] or 0), _src == "newest")
        if line:
            tech.append(line)
    except mode_cards.CardUnavailable as ex:
        tech.append(f"No picture: {ex}")
        return None
    except Exception as ex:  # noqa: BLE001 - a picture must never break the page
        tech.append(f"No picture: {type(ex).__name__}: {ex}")
        return None
    if state not in ("ready", "drawing"):
        tech.append(f"No picture: {url}")
        return None
    return {"state": state, "url": url if state == "ready" else None, "looks": mode_cards.looks(card),
            "records": card.get("footer") if _src == "newest" or int(res["std_level"] or 0) else None}


def _team_doc(app, doc, res, team, index, subs_of, hero_ids):
    """(one team, its part of Details). The team: `title`, `text` (its result or None), `picture` (`_picture`), `board` ({`squares`: the
    cells of the field} or None when it cannot be drawn), `units`, `artifact` ({`text`, `icon`} or None) and `notes`. A unit's `cell` is
    None when it is not on the board, `number` is what the board shows in its place."""
    units, notes, tech = _units(app, team, subs_of, int(res["std_level"] or 0))
    wrong_pet = mode_cards.pets_fit(app, team.get("rule"), units, res["std_level"]) is False if team["slots"] is not None else False
    if wrong_pet:  # what was logged is not what fought: neither a picture nor a board may show it
        units = [u for u in units if u[0] != "pet"]
        notes.append("The camp pet saved with this result is not the one the game gives this team, so no pet is shown.")
        tech.append(f"No picture: the saved camp pets {[t for t, _s in team['pets']]} are not the ones rule {team['rule']} gives this team"
                    + (f" at standard level {res['std_level']}." if res["std_level"] else "."))
    names = pages.names_of(app.db, "unit", [t for _, t, _, _ in units if t])
    hero_name = {t: (pages.tile_name(names, t) or "a hero") for t in team["heroes"]}
    squares = _field_squares(app, team)
    unknown_field = squares is None and bool(app.squares)
    if team["slots"] is None or team["artifact"] is None and team["template_artifact"] or unknown_field and "start" in team:
        tech.append(f"Not known: {team.get('why')}. After new results or a new game version run `{STARTS_COMMAND}`.")
    elif unknown_field:  # a climb's file: `tools.starts` does not read it
        tech.append("Not known: the file does not hold the squares of its field, and "
                    + ("the pack does not give this field the squares of a stage." if getattr(app, "stage_fields", None) else
                       f"the site cache does not say which fields have the squares of a stage: run `{FIELDS_COMMAND}`."))
    out, cells = [], {}
    for kind, tid, slot, parent in units:
        info = extra_units.describe(tid, hero_name.get(parent), kind == "sub") if tid else {"name": None, "half": None}
        label = (info["name"] or pages.tile_name(names, tid) or UNKNOWN.capitalize()) if tid else "extra unit"
        if tid and not pages.tile_name(names, tid) and not info["name"]:
            tech.append(f"unit {tid} has no name in the cache")
        cell = squares.get(str(slot)) if slot is not None and squares else None
        if cell is not None:
            cells[tid] = cell
        elif slot is not None:
            tech.append(f"Square {int(slot)} is not on the saved board.")
        tile = pages._tile(app, names, tid, None, hero_ids)
        out.append({"id": int(tid), "kind": kind, "name": label, "face": tile["face"] or None, "href": tile.get("href"), "half": info["half"],
                    "number": 1 + sum(u["cell"] is not None for u in out) if cell is not None else None, "square": None if slot is None else int(slot), "cell": cell and list(cell)})
    if {5021, 5027} <= set(cells) and 5021 in [u[1] for u in units] and 5027 in [u[1] for u in units]:
        first, second = _position_word(cells[5021], cells[5027])
        notes.append(f"Zanie's two turrets: on the picture Turret 1 is {first} and Turret 2 is {second}.")
    elif {5021, 5027} <= {u[1] for u in units}:
        notes.append("Zanie's two turrets are Turret 1 and Turret 2; no squares are saved for them.")
    if unknown_field:
        if team["slots"] is not None:
            notes.append("The squares of this field are not known yet, so the board is not drawn.")
    elif squares is None:
        tech.append("This cache has no squares row, so the board is not drawn.")
    picture = None if wrong_pet else _picture(app, doc, res, team, units, tech, index)
    looks, records = (picture.pop("looks"), picture.pop("records")) if picture else ({}, None)
    said_art, art_ = _artifact_note(app, team), _artifact(app, team)
    return ({"title": _team_title(app, doc, res, team), "text": result_words(app, res, team) or team["result"] or None, "picture": picture,
             "board": {"squares": [list(c) for c in squares.values()]} if squares and cells else None,
             "units": [{**u, **(looks.get(u["id"], {}) if u["kind"] == "hero" else {})} for u in out], "records": records, "boss": _boss_tile(app, doc, res, team),
             "artifact": said_art and {"text": said_art, "icon": art_["icon"] or None}, "notes": list(dict.fromkeys(notes))},
            {"title": team["title"], "notes": list(dict.fromkeys(tech))})


def _subs(app):
    out = {}
    for hid, blob in app.db.execute("SELECT id, json FROM heroes"):
        try:
            subs = json.loads(blob).get("subs")
        except (TypeError, ValueError, AttributeError):
            continue
        if isinstance(subs, list):
            out[hid] = [s for s in subs if isinstance(s, int)]
    return out


def result_doc(app, account, name, query=None, loaded=None):
    """The document of one result, or None (no such account or no such file in the listing: the caller answers 404). A Dream
    Hunt file holds up to two teams: `?team=start` draws the one it started from, anything else the improved one. Of a file
    with several groups `?stage=N` draws the team of group N, else the first one, and the page links to the others."""
    root = _root(app)
    if root is None or account not in modes.accounts(root):
        return None
    file = next((f for f in modes.files(root, account) if f[:-5] == name), None)
    if file is None:
        return None
    results, newest, fresh, week_of = _read(app, account, loaded and loaded[0])  # the check passes the account's files, read once
    roster, _text, roster_tech = _roster(app, account, newest)
    entries = loaded[1] if loaded else modes.classify(results, roster, _now(app))
    res = next((r for r in results if r["file"] == file), None)
    if res is None:
        return None
    doc = names_doc(app)
    hosted = pages.hosted(app)
    back = _account_link(modes.accounts(root), account)
    tech = [f"File: {res['file']} (account folder {account}). Save time of the file: {_when(res['mtime'])}."]
    if res["error"]:
        return {"page": "ModeResult", "title": "Modes: a result that cannot be shown", "banners": [], "props": {
            "state": "unreadable", "account": _account_label(account), "back": back, "refresh": None if hosted else REFRESH_SECONDS,
            "details": {"lines": [*tech, f"Why it cannot be shown: {res['error']}."], "teams": [], "damage": None}}}
    teams, score_text, notes = res["teams"], res["score_text"], list(res["notes"])
    obj, var = res, None
    if res["variants"]:
        want = "start" if (query or {}).get("team", [""])[0] == "start" else "teams"
        of_kind = _stages(res, want) or _stages(res, res["variants"][0]["which"])
        stage = (query or {}).get("stage", [""])[0]
        var = next((v for v in of_kind if str(v["teams"][0].get("stage")) == stage), of_kind[0])
        teams, notes = var["teams"], list(var["notes"]) + [n for n in res["notes"] if "stopped early" in n]
        ent = next((x for x in entries if x["sig"] == var["sig"]), None)  # the signature holds the group too
        if ent:
            obj, score_text = ent, ent["score_text"]
            if ent["score"] is not None and ent["source"] != (file, var["which"]):
                tech.append(f"The numbers come from {ent['source'][0]}, which scored the same team.")
        tech.append(f"This is the {var['label']} of the file.")
        for kind in ("held", "own"):
            n = var[kind]
            if n is not None:
                tech.append(f"{'Fresh seeds' if kind == 'held' else 'Search seeds'} in this file: {n['short']} ({n['n']} seeds).")
    if obj["problems"] and (obj["why"] or [""])[0] != "problems":  # else it is why this is not the best one
        notes.append(_problem_text(app, obj["problem_list"]))
    week = week_of(res)
    standing = _standing(obj, week)
    age, sentence = fresh(res, teams)
    if sentence:
        notes.append(sentence)
    ids = (("role ", res["role"]), ("group or stage ids ", res["group"]), ("standard level ", res["std_level"]))
    tech.append(f"Kind of file: {res['mode']}" + "".join(f"{', ' if k == 'role ' else '; '}{k}{v}" for k, v in ids if v is not None) + ".")
    if res["mode"] == "dream-hunt" and res["std_level"]:
        notes.append("In this mode the game scales every hero's level, so no level is shown on the pictures.")
    tech += res["tech"]
    if obj.get("reason"):
        tech.append(f"Reason: {obj['reason']}")
    if res["login_ms"] is not None:
        tech.append(f"Login of the heroes: {_login_text(res['login_ms'])}.")
    tech.append(roster_tech)
    heroes = {r[0] for r in app.db.execute("SELECT id FROM heroes")}
    subs_of = _subs(app)
    kind_of, others = (var["which"] if var else ""), []
    if var and len(of_kind) > 1:
        kind_of += f"-{teams[0].get('stage')}"  # each group has its own picture
        others = [{"number": n, "title": heading(app, doc, dict(res, teams=v["teams"]), v), "href": _variant_href(res, v)}
                  for n, v in enumerate(of_kind, 1) if v is not var]
    same = same_team_note(app, doc, res, results, roster)
    if same:
        notes.append(same)
    if getattr(app, "facts", None) is not None and res["mode"] in modes.TOWERS:
        app.facts.ensure([res])  # this floor's stored battles, filled in the background
    # the login that the file itself names, never one that `_read` worked out: the check makes the same picture without it
    login = res["login_ms"] if loaded else modes.read(root, account, file)["login_ms"]
    shown = []
    for i, t in enumerate(teams, 1):
        t, found = played(app, res, t)
        if found:
            notes.append(found)
        shown.append(_team_doc(app, doc, res, dict(t, variant=kind_of, login_ms=login), i, subs_of, heroes))
    label, condition = mode_label(doc, res["mode"]), _condition(var)
    title = _in_week(heading(app, doc, dict(res, teams=teams), var), label, week)
    words, damage = result_words(app, res), None
    if words:  # damage is not the score here: it moves to Details
        damage = f"Damage: {score_text}; each floor: {'; '.join(t['result'] for t in teams if t.get('result'))}."
        score_text = words
    updating = _updating(app, account)
    busy = updating and updating["state"] == "running" or any(t["picture"] and t["picture"]["state"] == "drawing" for t, _tech in shown)
    return {"page": "ModeResult", "title": title + (f", {condition}" if condition else ""), "banners": [], "props": {
        "state": "shown", "account": _account_label(account), "back": f"{back}?mode={res['mode']}#open", "refresh": None if hosted else 4 if busy else REFRESH_SECONDS, "updating": updating,
        "mode": {"key": res["mode"], "label": label}, "title": title, "condition": condition, "week": week, "text": score_text or "no score saved", "score": _score(score_text),
        "standing": standing, "why": (_why_text(app, obj) or None) if standing == "other" else None, "fresh": age, "aged": upgrades.fresh(
            app, [("team", res["login_ms"], "A result stays as it was tested; a newer test is saved as a new one.")], _now(app)),
        "played": _day(res["login_ms"]), "others": others, "notes": list(dict.fromkeys(notes)),
        "teams": [t for t, _tech in shown], "details": {"lines": tech, "teams": [x for _t, x in shown], "damage": damage}}}
