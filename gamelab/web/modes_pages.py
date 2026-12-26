"""HTML of `/modes` and `/modes/<account>/<result>` (WEB-12): the saved game-mode results and the lineup to copy.

Why: the page is read beside the game, while a search may still run, and the best lineup is copied into the game by
hand. `gamelab.web.modes` lists and reads `WORK/modes/<account>/*.json` on every request; this module only draws. The
boards are `board.field_svg` / `board.team_html` (as the stage page), the names, portraits and artifact icons are the
stage page's (`pages.names_of`, `pages._tile`, `art.url`). Every game or file string goes through `html.escape`; no
`style=`.

Words: every word outside the closed `Details` fold is one a player knows. Names come from the cache
(the `mode_names` meta key, built from the configs by `tools.web build`: Dream Realm bosses and levels, Dream Hunt bosses, tower
names and floors; unit names from the names table); an id with no name says "name not known yet", and the id goes inside
`Details`, with the file name, the group, the standard level, the seeds and the rest of what only a maintainer needs.

The URL never reaches the file system: `/modes/<account>/<result>` is looked up in the folder listing
(`modes.accounts`, `modes.files`), and only a name found there is opened, from the listing's own path.

Refresh (every 30 s): `static/live.js` fetches the same URL, swaps the content of `<div id="live">` when it changed, and puts
the scroll position and the open `<details>` back. It is a same-origin script and fetch, so the page's CSP
(`default-src 'self'; script-src 'self'`) allows it; a `<meta refresh>` would reload and lose the scroll position.
"""
import datetime
import html
import json
import re
import time
from collections import Counter
from urllib.parse import quote

from gamelab.web import art, board, extra_units, mode_cards, modes, pages

e = html.escape
REFRESH_SECONDS = 30
SCRIPT = '<script src="/static/live.js" defer></script>'
UNKNOWN = extra_units.UNKNOWN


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
    m = re.fullmatch(r"acct(\d+)", name or "")
    return f"Account {int(m.group(1))}" if m else str(name)


def _live(body, seconds=REFRESH_SECONDS):
    """The live area; `seconds` is the refresh time (a page with a picture still being drawn asks for a quick look)."""
    return (f'<link rel="stylesheet" href="/static/board.css"><div id="live" data-refresh="{seconds}">{body}</div>'
            + SCRIPT)


def _details(key, rows_html, label="Details"):
    """The one closed fold at the bottom of a page: everything only a maintainer needs."""
    return f'<details class="tech" data-key="{e(key)}"><summary>{e(label)}</summary>{rows_html}</details>'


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


def _stale_text(res, newest):
    return (f"Made before your last level-up: played with your heroes as of {_login_text(res['login_ms'])}; "
            f"your newest login is {_login_text(newest)}.")


def _link(res):
    return f'/modes/{quote(res["account"], safe="")}/{quote(res["name"], safe="")}'


def _now(app):
    return int(getattr(app, "modes_now", None) or time.time())


def refresh_note(app, account):
    """(html, running?): what the page says about the automatic roster refresh of `account`: a line while it runs, a line in
    plain words when it failed, nothing otherwise. Asking starts the refresh when a newer login is in the saved sessions."""
    ref = getattr(app, "refresher", None)
    if ref is None:
        return "", False
    try:
        meta = dict(app.db.execute("SELECT key, value FROM meta WHERE key IN ('account_name', 'account_login_ms')"))
        ms = meta.get("account_login_ms")
        got = ref.status(account, meta.get("account_name"), int(ms) if str(ms).isdigit() else None)
    except Exception:  # noqa: BLE001 - a page never breaks for the refresh
        return "", False
    if got["state"] == "running":
        return '<p class="muted" data-refreshing="1">Updating your heroes from your latest login. This page updates by itself.</p>', True
    if got["state"] == "failed":
        return f'<p class="bad" data-refresh-failed="1">Your heroes could not be updated from your latest login: {e(got["error"])}.</p>', False
    return "", False


def _roster(app, account, newest=None):
    """(roster dict or None, text, detail): the roster file of `tools.web roster`, else the cache's newest login when the cache
    is this account's (its hired heroes are not known there), else None. `text` is the sentence a player reads (it names the
    login the roster is from and warns when the account has a newer login, `newest`, in ms); `detail` says how to refresh it."""
    root = _root(app)
    roster = modes.read_roster(root, account) if root else None
    cmd = f"tools.web roster --acct {account} CAPTURES..."
    if roster:
        at = roster.get("login_ms")
        text = f"Your heroes and hires are checked against your roster as of {_login_text(at) if at else 'an unknown time'}."
        return roster, text, f"Roster file of the newest login; refresh with `{cmd}`."
    try:
        meta = dict(app.db.execute("SELECT key, value FROM meta WHERE key IN ('account_name', 'account_levels')"))
        if meta.get("account_name") == account and meta.get("account_levels"):
            doc = json.loads(meta["account_levels"])
            last = doc["logins"][-1]
            heroes = {int(t) for t in doc["rosters"][last["roster"]]}
            return ({"heroes": heroes, "hired": {}, "hire_days": None, "login_ms": last.get("ms"), "source": "the cache"},
                    f"Your heroes are checked against your roster as of {_login_text(last.get('ms'))}; hired heroes are not checked.",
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


def _entry_row(app, doc, entry, other, newest=None):
    file, which = entry["source"]
    note = [_why_text(app, entry)] if other else []
    if modes.stale(entry["res"], newest):
        note.append("Made before your last level-up.")
    if len(entry["sources"]) > 1:
        note.append(f"The same team is in {len(entry['sources']) - 1} other saved result(s).")
    return (f'<tr data-result="{e(file[:-5])}"><td><a href="{e(_variant_href(entry["res"], entry["variant"]))}">{e(_entry_heading(app, doc, entry))}</a>'
            f'{_portraits(app, entry["variant"]["teams"])}</td>'
            f'<td>{e(entry["score_text"] or "no score")}</td><td>{e(" ".join(n for n in note if n))}</td>'
            f'<td>{e(_when(entry["res"]["mtime"]))}</td></tr>')


def _row(app, doc, res, newest, other):
    if res["error"]:
        return (f'<tr class="bad"><td>A file that could not be read</td><td colspan="2">{e(_why_text(app, res))}</td>'
                f'<td>{e(_when(res["mtime"]))}</td></tr>')
    note = []
    if modes.stale(res, newest):
        note.append("Made before your last level-up.")
    if other:
        note.append(_why_text(app, res))
    return (f'<tr data-result="{e(res["name"] or "")}"><td><a href="{e(_link(res))}">{e(heading(app, doc, res))}</a>{_portraits(app, res["teams"])}</td>'
            f'<td>{e(result_words(app, res) or res["score_text"] or "no score")}</td><td>{e(" ".join(n for n in note if n))}</td>'
            f'<td>{e(_when(res["mtime"]))}</td></tr>')


def _table(app, doc, rows, newest, other):
    head = "<tr><th>Lineup</th><th>Result</th><th>Note</th><th>Saved</th></tr>"
    body = "".join((_entry_row(app, doc, r, other, newest) if "sig" in r else _row(app, doc, r, newest, other)) for r in rows)
    return f'<table class="modes-list">{head}{body}</table>'


# ---- floors of one tower won by one team: one row (WEB-12 A), the passed ones in a fold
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


def same_team_note(app, doc, res, results, roster):
    """For a floor whose row is a run of floors: "The same team won floors A to B." and whether the squares, pet and artifact
    (the saved ones, or the recovered ones) are the same on all of them or on which floors they differ; None otherwise."""
    mode = res.get("mode")
    if mode not in ("legend-trial", "dura") or len(res["teams"]) != 1 or not res.get("best"):
        return None
    cands = [r for r in results if r["mode"] == mode and r["best"] and not r["error"] and "sig" not in r]
    _other, runs = _group_floors(app, doc, mode, cands, roster)
    for _passed, (kind, payload) in runs:
        if kind != "group" or not any(x[2]["file"] == res["file"] for x in payload):
            continue

        def known(r):
            t, _ = played(app, r, r["teams"][0])
            sq = None
            if t.get("slots") is not None:  # the sources differ in whether the pets' squares are in `slots` too
                pets, slots = [tuple(p) for p in t.get("pets") or ()], list(t["slots"])
                rest = [s for s in slots[len(t["heroes"]):] if s not in [q for _tid, q in pets]]
                sq = (*slots[:len(t["heroes"])], *rest), tuple(pets)
            return sq, ((t["artifact"], t.get("artifact_level")) if t.get("artifact") is not None else None)
        first, last = payload[0][1], payload[-1][1]
        text = f"The same team won floors {first} to {last} of {payload[0][0]}."
        facts = [(x[1], *known(x[2])) for x in payload]
        mine = next(f for f, x in zip(facts, payload) if x[2]["file"] == res["file"])
        for idx, noun, plural in ((1, "squares and pet", "squares or pet"), (2, "artifact", "artifact")):
            have = [f for f in facts if f[idx] is not None]
            lost = [f[0] for f in facts if f[idx] is None]
            if lost:
                text += f" The {noun} {'is' if idx == 2 else 'are'} not recorded for floor{'' if len(lost) == 1 else 's'} " \
                        + ", ".join(map(str, lost)) + "."
            if len(have) < 2:
                continue
            ref = mine[idx] if mine[idx] is not None else have[0][idx]
            diff = [f[0] for f in have if f[idx] != ref]
            if diff:
                text += f" The {plural} differ on floor{'' if len(diff) == 1 else 's'} " + ", ".join(map(str, diff)) + "."
            elif not lost:
                text += f" The {noun} are the same on all of them." if idx == 1 else " The artifact is the same on all of them."
            else:
                text += f" Where the {noun} {'is' if idx == 2 else 'are'} recorded, {'it is' if idx == 2 else 'they are'} the same."
        both = " The squares and pet are the same on all of them. The artifact is the same on all of them."
        return text.replace(both, " The squares, pet and artifact are the same on all of them.")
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
    neighbouring floors of one tower won by one team (same heroes and artifact); each run is ("group", [(floor, res)...])
    or ("row", res). `passed` is set per run (the whole run is at or below the finished floor of its tower in `roster`)."""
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
            single.append((at[0], at[1], r, (at[0], tuple(sorted(t["heroes"])), t.get("artifact"),
                                             done is not None and at[1] <= done)))
        else:
            other.append(r)
    single.sort(key=lambda x: (x[0], x[1]))
    runs, cur = [], []
    for name, floor, r, k in single:
        if cur and cur[-1][3] == k and cur[-1][1] + 1 == floor:
            cur.append((name, floor, r, k))
        else:
            if cur:
                runs.append(cur)
            cur = [(name, floor, r, k)]
    if cur:
        runs.append(cur)
    out = []
    for run in runs:
        passed = run[0][3][3]
        out.append((passed, ("group", run) if len(run) > 1 else ("row", run[0][2])))
    return other, out


def _mini_team(app, heroes):
    """The heroes of a row as small portraits (48 px, CSS `mini-team`) side by side, the name under each."""
    names = pages.names_of(app.db, "unit", list(heroes))
    root, amap = getattr(app, "art_root", None), getattr(app, "art", None)
    out = []
    for t in heroes:
        nm = pages.tile_name(names, t) or "a hero"
        src = art.url(amap, root, "unit", t) if amap else None
        img = f'<img src="{e(src)}" alt="" width="48" height="48" loading="lazy">' if src else '<span class="mini-blank"></span>'
        out.append(f'<span class="mini" data-tid="{int(t)}" title="{e(nm)}">{img}<span class="mini-nm">{e(nm)}</span></span>')
    return f'<div class="mini-team">{"".join(out)}</div>'


def _hero_lists(teams):
    """The distinct hero lists of `teams` in order: the same heroes in another order are one list, an unreadable team is none."""
    out = {}
    for t in teams:
        if t.get("heroes"):
            out.setdefault(tuple(sorted(t["heroes"])), t["heroes"])
    return list(out.values())


def _portraits(app, teams):
    """The portraits of a listed row (WEB-14): one line per distinct hero list of its teams."""
    return "".join(_mini_team(app, heroes) for heroes in _hero_lists(teams))


def _not_simulated(doc, best, rest):
    """A line per tower of Dura's Trials with no row among the `best` results (the passed floors are among them): one with a
    result in `rest` was simulated and has none that can be played now."""
    seen, other = ({at[0] for r in rows for t in r["teams"] if (at := tower_floor(doc, "dura", t.get("stage")))}
                   for rows in (best, rest))
    names = dict.fromkeys(t["name"] for t in doc.get("towers") or [] if t.get("kind") == "dura" and t.get("name"))
    return "".join(f'<p class="muted" data-tower="none">{e(n)}: '
                   f'{"no saved result that can be played now; see Other results" if n in other else "not simulated yet"}</p>'
                   for n in names if n not in seen)


def count_rows(app):
    """([line], all of them?) for `tools.web cards` (WEB-14): the rows of the `/modes` page whose result has a readable team, and
    those that show the portraits of exactly that team (of a result with several, of one of its variants)."""
    root, page = _root(app), modes_page(app)
    shown = total = 0
    for account in modes.accounts(root) if root else []:
        results = {r["name"]: r for r in modes.read_all(root, account)}
        section = page.split(f'<section class="modes-account" data-account="{e(account)}">')[1].split("</section>")[0]
        for name, row in re.findall(r'<tr[^>]* data-result="([^"]*)">(.*?)</tr>', section, re.S):
            res = results.get(html.unescape(name))
            want = [sorted(map(sorted, _hero_lists(teams))) for teams in
                    [res["teams"], *(v["teams"] for v in res["variants"])]] if res else []
            if not any(want):
                continue
            total += 1
            got = sorted(sorted(map(int, re.findall(r'data-tid="(\d+)"', line))) for line in row.split('<div class="mini-team">')[1:])
            shown += got in want
    return [f"mode rows: {shown} of {total} result rows with a team show its portraits"], shown == total


def _group_row(app, doc, run, newest):
    name, first, last = run[0][0], run[0][1], run[-1][1]
    res0 = run[0][2]
    team = res0["teams"][0]
    wins = [x[2]["teams"][0].get("wins") for x in run]
    seeds = {x[2]["teams"][0].get("seeds") for x in run}
    if None in wins or None in seeds:
        result = "one team"
    elif len(seeds) == 1 and len(set(wins)) == 1:
        result = f"one team, {wins[0]:g} of {next(iter(seeds)):g} test battles on every floor"
    else:
        result = f"one team, {min(wins):g} to {max(wins):g} wins of {min(seeds):g} to {max(seeds):g} test battles on each floor"
    times = [time_text(app, x[2]) for x in run]
    note = ""
    if all(times):
        avgs = [float(t.split()[3]) for t in times]
        note = f"average winning battle {sum(avgs) / len(avgs):.1f} s."
    stale = [x[1] for x in run if modes.stale(x[2], newest)]
    if stale:
        note = (note + " " if note else "") + ("Made before your last level-up." if len(stale) == len(run)
                                                else "Floors " + ", ".join(map(str, stale)) + " were made before your last level-up.")
    return (f'<tr data-group="1" data-result="{e(res0["name"] or "")}"><td><a href="{e(_link(res0))}">{e(name)}, floors {first} to {last}</a>'
            f'{_mini_team(app, team["heroes"])}</td><td>{e(result)}</td><td>{e(note)}</td>'
            f'<td>{e(_when(max(x[2]["mtime"] or 0 for x in run)))}</td></tr>')


def _tower_table(app, doc, key, account, best, roster, newest):
    """The table of a tower mode's best rows: runs of floors as one row, the passed ones in a closed fold."""
    head = "<tr><th>Lineup</th><th>Result</th><th>Note</th><th>Saved</th></tr>"

    def line(item):
        kind, payload = item
        return _group_row(app, doc, payload, newest) if kind == "group" else _row(app, doc, payload, newest, False)
    other, runs = _group_floors(app, doc, key, best, roster)
    live = "".join(line(x) for p, x in runs if not p) + "".join(_row(app, doc, r, newest, False) for r in other)
    passed = [x for p, x in runs if p]
    out = f'<table class="modes-list">{head}{live}</table>' if live else '<p class="muted">Every saved floor of this mode is one you have passed.</p>'
    if passed:
        n = sum(len(x[1]) if x[0] == "group" else 1 for x in passed)
        out += (f'<details data-key="{e(account)}-{e(key)}-passed"><summary>Floors you\'ve passed ({n})</summary>'
                f'<table class="modes-list">{head}{"".join(line(x) for x in passed)}</table></details>')
    return out


def _tech_file_rows(app, account, results, entries):
    """The Details table of an account: one row per file, with the facts only a maintainer needs."""
    out = ['<table class="modes-list"><tr><th>File</th><th>Mode</th><th>Group or stage ids</th><th>Standard level</th>'
           '<th>Role</th><th>Why not best</th></tr>']
    for r in sorted(results, key=lambda r: r["file"]):
        link = f'<a href="{e(_link(r))}">{e(r["file"])}</a>' if r["name"] and not r["error"] else e(r["file"])
        out.append(f'<tr><td>{link}</td><td>{e(str(r["mode"] or ""))}</td><td>{e(str(r["group"] if r["group"] is not None else ""))}</td>'
                   f'<td>{e(str(r["std_level"] if r["std_level"] is not None else ""))}</td><td>{e(str(r["role"] or ""))}</td>'
                   f'<td>{e(str(r["reason"] or r["error"] or ""))}</td></tr>')
    out.append("</table>")
    return "".join(out)


def modes_page(app, query=None):
    root = _root(app)
    doc = names_doc(app)
    out = ['<p class="muted">The best saved result of each mode for each account, read fresh on every load; this page '
           f'refreshes itself every {REFRESH_SECONDS} seconds.</p>']
    accts = modes.accounts(root) if root else []
    if root is None:
        out.append("<p>No modes folder is set for this server.</p>")
    elif modes.registered(root) is None:
        out.append("<p>No account is set up on this computer: the folder with the account files is missing.</p>")
    elif not accts:
        out.append("<p>No account folder with saved results yet.</p>")
    tech = []
    fast = False
    for account in accts:
        results = modes.read_all(root, account)
        newest = _newest_result_login(app, account, results)
        roster, roster_text, roster_tech = _roster(app, account, newest)
        entries = modes.classify(results, roster, _now(app))
        note, busy = refresh_note(app, account)
        fast = fast or busy
        if getattr(app, "facts", None) is not None:
            app.facts.ensure(results)  # the stored battles' times and squares, filled in the background
        out.append(f'<section class="modes-account" data-account="{e(account)}"><h2>{e(_account_label(account))}</h2>'
                   f'<p class="muted">{e(roster_text)}</p>{note}')
        if not results:
            out.append('<p class="muted">No saved results yet.</p>')
        known = {k for k, _ in modes.MODES}
        for key, _label in modes.MODES:
            rows = [r for r in results if r["mode"] == key and not r["error"] and not r["variants"]] \
                + [x for x in entries if x["mode"] == key]
            when = lambda x: -((x["res"]["mtime"] if "sig" in x else x["mtime"]) or 0)  # noqa: E731
            best = sorted((r for r in rows if r["best"]), key=when)
            rest = sorted((r for r in rows if not r["best"]), key=when)
            if not rows:
                continue
            out.append(f'<h3 data-mode="{e(key)}">{e(mode_label(doc, key))}</h3>')
            if best and key in ("legend-trial", "dura"):
                out.append(_tower_table(app, doc, key, account, best, roster, newest))
            else:
                out.append(_table(app, doc, best, newest, False) if best else '<p class="muted">No result that can be played yet.</p>')
            if key == "dura":
                out.append(_not_simulated(doc, best, rest))
            if rest:
                out.append(f'<details data-key="{e(account)}-{e(key)}-other"><summary>Other results ({len(rest)})</summary>'
                           f'{_table(app, doc, rest, newest, True)}</details>')
        broken = sorted((r for r in results if r["error"] or r["mode"] not in known), key=lambda r: r["file"])
        if broken:
            out.append(f'<h3>Files that could not be used ({len(broken)})</h3>{_table(app, doc, broken, newest, True)}')
        out.append("</section>")
        tech.append(f"<h4>{e(account)}</h4><p>{e(roster_tech)}</p>{_tech_file_rows(app, account, results, entries)}")
    if tech:
        out.append(_details("modes-details", "".join(tech)))
    return pages.layout("Game modes", _live("".join(out), 4 if fast else REFRESH_SECONDS), app.banners)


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


def _card_section(app, doc, res, team, units, notes, tech, index):
    """(section html, drawing?) with the team as a design A picture, or None when no picture can be made for it (the reason
    goes to `tech`, and the page draws its own board instead)."""
    if team["slots"] is None or any(k == "extra" for k, _t, _s, _p in units):
        return None
    title = _team_title(app, doc, res, team)
    cells = _field_squares(app, team)
    try:
        card, _src = mode_cards.build_card(app, res["account"], dict(team, login_ms=res["login_ms"]), units, title,
                                           (team.get("plain") if res["mode"] in modes.TOWERS and team.get("plain") else team["result"]) or "", _boss_unit(doc, res, team), std=int(res["std_level"] or 0),
                                           cells=cells)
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
    if state == "ready":
        shown = (f'<a href="{e(url)}"><img class="modecard" src="{e(url)}" alt="{e(title)}" loading="lazy"></a>')
    elif state == "drawing":
        shown = '<p class="muted" data-drawing="1">Drawing this picture; it appears here in a few seconds.</p>'
    else:
        tech.append(f"No picture: {url}")
        return None
    return (f'<section class="stagecard modes-team" id="team-{index}">'  # the picture carries its own title
            f'{shown}' + "".join(f'<p class="muted">{e(n)}</p>' for n in dict.fromkeys(notes)) + "</section>"), state == "drawing"


def _team_section(app, doc, res, team, index, subs_of, hero_ids):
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
    said_art = _artifact_note(app, team)
    if said_art:
        notes.append(said_art)
    if team["slots"] is None or team["artifact"] is None and team["template_artifact"] or unknown_field and "start" in team:
        tech.append(f"Not known: {team.get('why')}. After new results or a new game version run `{STARTS_COMMAND}`.")
    elif unknown_field:  # a climb's file: `tools.starts` does not read it
        tech.append("Not known: the file does not hold the squares of its field, and "
                    + ("the pack does not give this field the squares of a stage." if getattr(app, "stage_fields", None) else
                       f"the site cache does not say which fields have the squares of a stage: run `{FIELDS_COMMAND}`."))
    tiles, cards, lines, cells = [], [], [], {}
    for kind, tid, slot, parent in units:
        info = extra_units.describe(tid, hero_name.get(parent), kind == "sub") if tid else {"name": None, "half": None, "ring": None}
        if tid:
            label = info["name"] or pages.tile_name(names, tid) or UNKNOWN.capitalize()
            extra = {"name": label, "title": label}
            if info["half"]:
                extra.update(half=info["half"], ring=info["ring"])
            if not pages.tile_name(names, tid) and not info["name"]:
                tech.append(f"unit {tid} has no name in the cache")
        else:
            extra, label = {"name": "extra unit", "title": "extra unit"}, "extra unit"
        small = kind != "hero"
        card = pages._tile(app, names, tid, None, hero_ids, pet=small, **extra)
        cards.append(card)
        if slot is not None and squares and str(slot) in squares:
            tiles.append(pages._tile(app, names, tid, squares[str(slot)], hero_ids, pet=small, **extra))
            cells[tid] = squares[str(slot)]
        elif slot is not None:
            tech.append(f"Square {int(slot)} is not on the saved board.")
        where = f"square {int(slot)}" if slot is not None else "no square"
        lines.append(f'<li data-kind="{kind}" data-tid="{int(tid)}">{e(label)} (unit {int(tid)}, {kind}): {e(where)}</li>')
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
    drawing = False
    carded = None if wrong_pet else _card_section(app, doc, res, team, units, notes, tech, index)
    if carded is not None:
        section, drawing = carded
        tech_html = (f'<h4>{e(team["title"])}</h4><ol class="slots">{"".join(lines)}</ol>'
                     + "".join(f"<p>{e(n)}</p>" for n in dict.fromkeys(tech)))
        return section, tech_html, drawing
    board_html = board.field_svg([], squares, tiles) if squares and tiles else ""
    said = result_words(app, res, team) or team["result"]
    sub = f'<p class="sub">{e(said)}</p>' if said else ""
    section = (f'<section class="stagecard modes-team" id="team-{index}"><div class="pill">{e(_team_title(app, doc, res, team))}</div>'
               f'{sub}{board_html}{board.team_html(cards, _artifact(app, team))}'
               + "".join(f'<p class="muted">{e(n)}</p>' for n in dict.fromkeys(notes)) + "</section>")
    tech_html = (f'<h4>{e(team["title"])}</h4><ol class="slots">{"".join(lines)}</ol>'
                 + "".join(f"<p>{e(n)}</p>" for n in dict.fromkeys(tech)))
    return section, tech_html, drawing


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


def result_page(app, account, name, query=None, loaded=None):
    """The page of one result, or None (no such account or no such file in the listing: the caller answers 404). A Dream
    Hunt file holds up to two teams: `?team=start` draws the one it started from, anything else the improved one. Of a file
    with several groups `?stage=N` draws the team of group N, else the first one, and the page links to the others."""
    root = _root(app)
    if root is None or account not in modes.accounts(root):
        return None
    file = next((f for f in modes.files(root, account) if f[:-5] == name), None)
    if file is None:
        return None
    if loaded is None:  # the check passes the account's files, read once
        results = modes.read_all(root, account)
        roster, _, _ = _roster(app, account, _newest_result_login(app, account, results))
        loaded = (results, modes.classify(results, roster, _now(app)))
    results, entries = loaded
    res = next((r for r in results if r["file"] == file), None)
    if res is None:
        return None
    doc = names_doc(app)
    newest = _newest_result_login(app, account, results)
    back = '<p><a href="/modes">All modes</a></p>'
    tech = [f"<p>File: {e(res['file'])} (account folder {e(account)}), saved {e(_when(res['mtime']))}.</p>"]
    if res["error"]:
        tech.append(f"<p>Why it cannot be shown: {e(res['error'])}.</p>")
        body = (f'{back}<p class="bad" data-error="1">This result cannot be shown: the file could not be read.</p>'
                f'<p class="muted">Saved {e(_when(res["mtime"]))}; {e(_account_label(account))}.</p>' + _details("result-details", "".join(tech)))
        return pages.layout("Game modes", _live(body), app.banners)
    teams, score_text, notes = res["teams"], res["score_text"], list(res["notes"])
    best, why_obj, var = res["best"], res, None
    facts = [_account_label(account), f"saved {_when(res['mtime'])}"]
    if res["variants"]:
        want = "start" if (query or {}).get("team", [""])[0] == "start" else "teams"
        of_kind = _stages(res, want) or _stages(res, res["variants"][0]["which"])
        stage = (query or {}).get("stage", [""])[0]
        var = next((v for v in of_kind if str(v["teams"][0].get("stage")) == stage), of_kind[0])
        teams, notes = var["teams"], list(var["notes"]) + [n for n in res["notes"] if "stopped early" in n]
        ent = next((x for x in entries if x["sig"] == var["sig"]), None)  # the signature holds the group too
        if ent:
            best, why_obj, score_text = ent["best"], ent, ent["score_text"] or "no score saved"
            if ent["problems"]:
                notes.append(_problem_text(app, ent["problem_list"]))
            if ent["score"] is not None and ent["source"] != (file, var["which"]):
                tech.append(f"<p>The numbers come from {e(ent['source'][0])}, which scored the same team.</p>")
        tech.append(f"<p>This is the {e(var['label'])} of the file.</p>")
        for kind in ("held", "own"):
            n = var[kind]
            if n is not None:
                tech.append(f"<p>{'Fresh seeds' if kind == 'held' else 'Search seeds'} in this file: {e(n['short'])} ({n['n']} seeds).</p>")
    elif res["problems"]:
        notes.append(_problem_text(app, res["problem_list"]))
    if best:
        facts.append("the best saved result of its kind")
    else:
        why = _why_text(app, why_obj)
        facts.append("not the best saved result" + (f": {why.rstrip('.')}" if why else ""))
    if modes.stale(res, newest):
        notes.append(_stale_text(res, newest))
    tech.append(f"<p>Kind of file: {e(str(res['mode']))}, role {e(str(res['role']))}; group or stage ids {e(str(res['group']))}; "
                f"standard level {e(str(res['std_level']))}.</p>")
    if res["mode"] == "dream-hunt" and res["std_level"]:
        notes.append("In this mode the game scales every hero's level, so no level is shown on the pictures.")
    tech += [f"<p>{e(t)}</p>" for t in res["tech"]]
    if why_obj.get("reason"):
        tech.append(f"<p>Reason: {e(str(why_obj['reason']))}</p>")
    roster, roster_text, roster_tech = _roster(app, account, newest)
    tech.append(f"<p>{e(roster_tech)}</p>")
    heroes = {r[0] for r in app.db.execute("SELECT id FROM heroes")}
    subs_of = _subs(app)
    sections, drawing, notes_html_extra = [], False, []
    kind_of, others = (var["which"] if var else ""), ""
    if var and len(of_kind) > 1:
        kind_of += f"-{teams[0].get('stage')}"  # each group has its own picture
        others = '<p data-others="1">Other teams of this result: ' + ", ".join(
            f'<a href="{e(_variant_href(res, v))}">{n}. {e(heading(app, doc, dict(res, teams=v["teams"]), v))}</a>'
            for n, v in enumerate(of_kind, 1) if v is not var) + ".</p>"
    same = same_team_note(app, doc, res, results, roster)
    if same:
        notes_html_extra.append(same)
    if getattr(app, "facts", None) is not None and res["mode"] in modes.TOWERS:
        app.facts.ensure([res])  # this floor's stored battles, filled in the background
    for i, t in enumerate(teams, 1):
        t, found = played(app, res, t)
        if found:
            notes_html_extra.append(found)
        section, tech_html, busy = _team_section(app, doc, res, dict(t, variant=kind_of), i, subs_of, heroes)
        sections.append(section)
        tech.append(tech_html)
        drawing = drawing or busy
    title = heading(app, doc, dict(res, teams=teams), var)
    words = result_words(app, res)
    if words:  # damage is not the score here: it moves to Details
        tech.append(f"<p>Damage: {e(score_text)}; each floor: {e('; '.join(t['result'] for t in teams if t.get('result')))}.</p>")
        score_text = words
    head = (f'<h2>{e(title)}</h2><p data-score="1"><b>{e(score_text or "no score saved")}</b></p>'
            f'<p class="muted">{e("; ".join(facts))}.</p>')
    notes_html = "".join(f'<p class="muted" data-note="1">{e(n)}</p>' for n in dict.fromkeys(notes + notes_html_extra))
    refreshing, busy = refresh_note(app, account)
    drawing = drawing or busy
    body = back + head + others + refreshing + notes_html + "".join(sections) + _details("result-details", "".join(tech))
    return pages.layout(mode_label(doc, res["mode"]), _live(body, 4 if drawing else REFRESH_SECONDS), app.banners)
