"""OPT-66 step 4: the "Copied teams" of the stage page as plain data, read from the record ladder's stage file.

Why. `tools.ladder` plays each stage's stored record formations with the account's newest login and writes one file
per stage, `<main work folder>/ladder/<account>/stages/<Stage ID>.json` (its shape and its check are
`gamelab/ladder.py`). The stage page shows the pick on the board, then a table of every played formation (webui/src/pages/Stage.jsx).
There is no cache table and no change to the stage's status or to the saved-result read model, because a ladder file is not a
`tools.lineup` search result.

- **When there are facts.** Only when `app.ladder_root` is set (`tools.web serve` sets it) and the stage's file
  passes `gamelab.ladder.check_doc` and names this stage; else `stage_facts` is None.
  `tools.web check` and the page tests build an App without the attribute, so they never see them (READ IN CODE
  tools/web.py `_open_app`).
- **Copied, not searched.** The page always says so, gives the newest login a run checked the file with
  (`inputs.login_ms`) and says that the owner's hero builds, pets and artifact level are not copied.
- **Not checked (step 4c), out of date (step 4b).** The site holds no digest of the hero records a file was played with,
  so it does not judge by the account whether a file is out of date. `stale` is `login` when no run has checked the file against
  the login the site shows: the file's `inputs.login_ms` (the newest login a run found its inputs in) is below the
  cache's `account_login_ms` (READ IN CODE tools/web.py `_account`: the login its roster was built from).
  `tools.ladder run` updates a fresh file's login without play, so the state goes away with the next run, played or
  kept. A stage behind the account's position on its line is out of that run's scope, so there it is `behind`: the page gives no
  advice. The cache holds no position; it is read from the account's own stage files (`_behind`). Else a file of another pack than
  the site's current one (`app.site.pack`) is `pack`; the rows stay in every case. A file of the same or a later
  login than the cache's is not marked. No mark is not "up to date": `tools.ladder run` remains the judge
  of what it replays.
- **A hire that ended (step 3b).** A played row holds `hire_ends`, the second the first hire among its hired heroes
  ends. A row whose `hire_ends` is below the clock (`app.ladder_now` when set, else this computer's; strict, as the client's test)
  has the hire `ended` in place of `hired`.
- **Engine errors.** A file of status `errors` (every test battle of its played rows was a host error) has the file's counts. In a
  file of any status a row with host errors says how many of its test battles did not finish, so a formation that errors does not
  read as one that lost.
- **Units of the pick.** A played row holds hero ids and squares: `squares` are the heroes' in hero order and then
  those of their extra units, `pet_squares` those of the pet and its extra unit (READ IN CODE tools/ladder.py
  `stage_task`). It holds no id for an extra unit or a pet. An extra unit is named from the cache's `heroes` rows
  (`subs`), in team order and each hero's list order, as `tools.lineup.sub_units` orders them (ASSUMED equal to the
  template's order; when the cache lists another number of units than the row has extra squares, none is named and
  each is an `Extra unit`). A pet square is a pet named `Pet` with no portrait.
- **Names** are the page's own (`pages.unit_facts`, `pages.hero_facts`): the English name or `an unnamed unit`, never a codename, an id or the
  stored Han text. This module loads no lupa, no `tools.ladder` and no `tools.lineup`, and writes no HTML.
"""
import json
import time
from collections import Counter
from pathlib import Path

from gamelab import ladder
from gamelab.web import art, levels

# why a stored formation was not played, in a reader's words (the cases of gamelab.ladder.CASES but `ok`)
WHY = {"multi_team": "more than one team", "multi_field": "more than one battlefield",
       "bad_units": "units that cannot be read as one team", "unowned": "a hero this account does not have",
       "expired_hire": "a hired hero whose hire has ended", "too_many": "more heroes than the formation holds",
       "bad_squares": "squares that do not fit this stage"}
OTHER_WHY = "another reason"
PETS = ("Pet", "Pet's second unit")  # the labels of the pet squares, in the file's order
EXTRA = "Extra unit"


def load(root, name, stage):
    """The checked stage file `<root>/<name>/stages/<stage>.json`, or None: no root, no name (or one that is not a
    single folder name), no file, an unreadable or truncated one, one that fails `gamelab.ladder.check_doc`, or one
    whose `stage` is another stage."""
    if root is None or not name or Path(str(name)).name != str(name) or str(name) == "..":
        return None
    try:
        with open(Path(root) / str(name) / "stages" / f"{int(stage)}.json", encoding="utf-8") as f:
            doc = ladder.check_doc(json.load(f))
    except (OSError, ValueError):  # ValueError: not JSON, not UTF-8, or not a version 1 stage file
        return None
    return doc if doc["stage"] == stage else None


def _secs(row):
    """The average seconds of a row's won battles with one decimal, None with no win."""
    return f"{row['ms'] / row['wins'] / 1000:.1f}" if row["wins"] > 0 else None


def _subs(app, team):
    """The extra units of `team`'s heroes from the cache: each hero's `subs` list, in team order."""
    out = []
    for hero in team:
        row = app.db.execute("SELECT json FROM heroes WHERE id=?", (hero,)).fetchone()
        try:
            subs = json.loads(row[0]).get("subs") if row else None
        except (TypeError, ValueError, AttributeError):
            subs = None
        if isinstance(subs, list):
            out += [s for s in subs if isinstance(s, int) and not isinstance(s, bool)]
    return out


def _units(app, row):
    """[(kind, tid, slot, label)] of a played row: its heroes, then the extra units (`sub`), then the pet squares
    (`pet`), as `pages.unit_facts` takes them. `tid` is 0 and `label` the name for a unit the file and the cache give no id for."""
    team = row["team"]
    units = [("hero", t, s, None) for t, s in zip(team, row["squares"])]
    extra, subs = row["squares"][len(team):], _subs(app, team)
    if len(subs) != len(extra):  # not the units the cache lists: none is named
        subs = [0] * len(extra)
    units += [("sub", t, s, None if t else EXTRA) for t, s in zip(subs, extra)]
    return units + [("pet", 0, s, PETS[min(i, len(PETS) - 1)]) for i, s in enumerate(row["pet_squares"])]


def artifact(app, aid, level):
    """{"text", "icon"} of a formation's artifact."""
    from gamelab.web import pages  # it imports this module, inside `stage_doc`
    if not aid:
        return {"text": "No artifact", "icon": None}
    got = pages.names_of(app.db, "artifact", [aid]).get(aid)
    amap, root = getattr(app, "art", None), getattr(app, "art_root", None)
    return {"text": (got[0] if got and got[1] == "en" and got[0] else f"Artifact {int(aid)}") + (f", level {level}" if level else ""),
            "icon": art.url(amap, root, "fairy", aid) if amap else None}


def _rows(app, played):
    """The played formations in file order: the heroes, what they won here, how often other players' copies won, and what is different: not an
    exact copy, a hired hero, whether its hire has ended by the clock, how many of its test battles had engine errors."""
    from gamelab.web import pages
    heroes = pages.hero_facts(app, [t for r in played for t in r["team"]])
    now = int(getattr(app, "ladder_now", None) or time.time())  # as modes_pages reads `app.modes_now`
    count = lambda x: None if x is None else int(x)  # noqa: E731
    return [{"heroes": [heroes[t] for t in r["team"]], "won": int(r["wins"]), "of": int(r["seeds"]), "secs": _secs(r),
             "others_won": count(r["copy_wins"]), "others_of": count(r["copy_tries"]), "exact": bool(r["exact"]),
             "hire": "ended" if r["hire_ends"] is not None and r["hire_ends"] < now else "hired" if r["hired"] else None, "errors": int(r["errors"] or 0)}
            for r in played]


def _why(rows):
    """{"text", "count"} for each case of rows that were not played, in the order of `gamelab.ladder.CASES`."""
    c = Counter(WHY.get(r["case"], OTHER_WHY) for r in rows)
    order = [WHY[k] for k in ladder.CASES if k in WHY] + [OTHER_WHY]
    return [{"text": w, "count": c[w]} for w in order if c[w]]


def _behind(root, name, doc):
    """Whether `doc`'s stage is behind the account's position on its line, by the positions a run wrote in the
    account's stage files (positions only grow). Until a run has seen the later position the answer is no."""
    if doc["position"] > doc["number"]:
        return True
    # shortcut: with a stale file this reads the account's folder, about 0.5 ms a file (MEASURED, 60 files); the
    # highest stages come first because the newest run reaches furthest
    ids = sorted((int(p.stem) for p in (Path(root) / str(name) / "stages").glob("*.json") if p.stem.isdecimal()),
                 reverse=True)
    others = (load(root, name, i) for i in ids)
    return any(d is not None and d["line"] == doc["line"] and d["position"] > doc["number"] for d in others)


def _stale(app, name, doc):
    """(why the file may be old, the cache's login in ms for `login`): the states of the module's text, None for none of them."""
    inputs = doc["inputs"]
    meta = dict(app.db.execute("SELECT key, value FROM meta WHERE key IN ('account_name', 'account_login_ms')"))
    ms = str(meta.get("account_login_ms"))
    if meta.get("account_name") in (None, "", str(name)) and ms.isdigit() and inputs["login_ms"] < int(ms):
        return ("behind", None) if _behind(app.ladder_root, name, doc) else ("login", int(ms))
    return ("pack" if app.site.pack and inputs["pack_hash"] != app.site.pack else None), None


def stage_facts(app, stage):
    """What the stage page says of the copied teams, or None when `app.ladder_root` is not set or the stage has no valid file for the site's
    account (`app.site.name`). `push.shown` puts the times in words."""
    name = getattr(app.site, "name", None)
    doc = load(getattr(app, "ladder_root", None), name, stage)
    if doc is None:
        return None
    from gamelab.web import pages  # it imports this module, inside `stage_doc`
    rows = doc["formations"]
    played = [r for r in rows if r["case"] == "ok"]
    stale, newest = _stale(app, name, doc)
    pick = rows[0] if doc["teams"] else None
    return {"state": "won" if doc["status"] in ladder.WINNING else doc["status"], "stale": stale, "newest_ms": newest, "login_ms": doc["inputs"]["login_ms"],
            "battles": len(doc["inputs"]["seeds"]), "stored": len(rows), "rows": _rows(app, played), "why": _why(rows) if doc["status"] == "unplayed" else [],
            "errors": {"n": sum(r["errors"] for r in played), "of": sum(r["seeds"] for r in played)} if doc["status"] == "errors" else None,
            "pick": pick and {"won": int(pick["wins"]), "of": int(pick["seeds"]), "secs": _secs(pick), "units": pages.unit_facts(app, _units(app, pick)),
                              "artifact": artifact(app, pick["artifact"], pick["artifact_level"])},
            "details": [f"Copied teams: account folder {name}, played at the login of {levels.ms_text(doc['inputs']['login_ms'])}. "
                        "They are played again by: python -m tools.ladder run"]}
