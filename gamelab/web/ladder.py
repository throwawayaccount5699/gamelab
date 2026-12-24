"""OPT-66 step 4: the "Copied teams" panel of the stage page, read from the record ladder's stage file.

Why. `tools.ladder` plays each stage's stored record formations with the account's newest login and writes one file
per stage, `<main work folder>/ladder/<account>/stages/<Stage ID>.json` (its shape and its check are
`gamelab/ladder.py`). The maintainer reads the result on the site, so the stage page gets one folding panel after
"Saved teams": the pick on the hex board with its team row and artifact, then a table of every played formation. It
is the smallest addition: no cache table, no new page, and no change to the stage's status or to the saved-result
read model, because a ladder file is not a `tools.lineup` search result.

- **When there is a panel.** Only when `app.ladder_root` is set (`tools.web serve` sets it) and the stage's file
  passes `gamelab.ladder.check_doc` and names this stage; else `panel_html` is "" and the page is what it was.
  `tools.web check` and the page tests build an App without the attribute, so they never see the panel (READ IN CODE
  tools/web.py `_open_app`, gamelab/web/check.py `board_page`, which expects one board on a stage page).
- **Copied, not searched.** The panel always says so, names the newest login a run checked the file with
  (`inputs.login_ms`) and says that the owner's hero builds, pets and artifact level are not copied.
- **Not checked (step 4c), out of date (step 4b).** The site holds no digest of the hero records a file was played with,
  so it does not judge by the account whether a file is out of date. It says when no run has checked the file against
  the login the site shows: the file's `inputs.login_ms` (the newest login a run found its inputs in) is below the
  cache's `account_login_ms` (READ IN CODE tools/web.py `_account`: the login its roster was built from).
  `tools.ladder run` updates a fresh file's login without play, so the line goes away with the next run, played or
  kept. A stage behind the account's position on its line is out of that run's scope, so there the line gives no
  advice: it says that the stage is behind and names the file's login. The cache holds no position; it is read from
  the account's own stage files (`_behind`). Else a file of another pack than the site's current one
  (`app.site.pack`) gets a line saying it is out of date; the rows stay in both cases. A file of the same or a later
  login than the cache's is not marked. The line is absent, never "up to date": `tools.ladder run` remains the judge
  of what it replays.
- **A hire that ended (step 3b).** A played row holds `hire_ends`, the second the first hire among its hired heroes
  ends. The note cell of a row whose `hire_ends` is below the clock (`app.ladder_now` when set, else this
  computer's; strict, as the client's test) says `hired hero, the hire has ended` in place of `hired hero`.
- **Engine errors.** A file of status `errors` (every test battle of its played rows was a host error) says so in
  one line with the file's counts, under its rows. In a file of any status a row with host errors says in its note
  how many of its test battles did not finish, so a formation that errors does not read as one that lost.
- **Units of the pick.** A played row holds hero ids and squares: `squares` are the heroes' in hero order and then
  those of their extra units, `pet_squares` those of the pet and its extra unit (READ IN CODE tools/ladder.py
  `stage_task`). It holds no id for an extra unit or a pet. An extra unit is named from the cache's `heroes` rows
  (`subs`), in team order and each hero's list order, as `tools.lineup.sub_units` orders them (ASSUMED equal to the
  template's order; when the cache lists another number of units than the row has extra squares, none is named and
  each is drawn as `Extra unit`). A pet square is drawn as a pet tile named `Pet` with no portrait.
- **Names.** Tiles and chips are built as `pages.stage_card` and `pages.saved_teams` build them: the English name or
  `an unnamed unit`, never a codename, an id or the stored Han text; the artifact as `pages.artifact_of` words it.
- Every string from the file or the cache goes through `html.escape`; no `style=` and no script (the server's
  Content-Security-Policy forbids them). This module loads no lupa, no `tools.ladder` and no `tools.lineup`.
"""
import html
import json
import time
from collections import Counter
from pathlib import Path

from gamelab import ladder
from gamelab.web import art, board, levels

e = html.escape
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
    """The average seconds of a row's won battles with one decimal, `-` with no win."""
    return f"{row['ms'] / row['wins'] / 1000:.1f}" if row["wins"] > 0 else "-"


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
    (`pet`). `tid` is 0 and `label` the tile's name for a unit the file and the cache give no id for."""
    team = row["team"]
    units = [("hero", t, s, None) for t, s in zip(team, row["squares"])]
    extra, subs = row["squares"][len(team):], _subs(app, team)
    if len(subs) != len(extra):  # not the units the cache lists: none is named
        subs = [0] * len(extra)
    units += [("sub", t, s, None if t else EXTRA) for t, s in zip(subs, extra)]
    return units + [("pet", 0, s, PETS[min(i, len(PETS) - 1)]) for i, s in enumerate(row["pet_squares"])]


def _artifact(app, pages, row):
    """The pick's artifact for `board.team_html`: {"name", "level", "icon"}, the name as `pages.artifact_of` words it."""
    aid = row["artifact"]
    if not aid:
        return {"name": "No artifact", "level": None, "icon": None}
    got = pages.names_of(app.db, "artifact", [aid]).get(aid)
    amap, root = getattr(app, "art", None), getattr(app, "art_root", None)
    return {"name": got[0] if got and got[1] == "en" and got[0] else f"artifact {int(aid)}",
            "level": row["artifact_level"], "icon": art.url(amap, root, "fairy", aid) if amap else None}


def _pick(app, pages, row, lineup, enemy_names):
    """The pick's card: what it won, the board with the enemy lineup and the pick's units on their squares (no board
    when the cache has no squares), then the artifact tab and the team row."""
    squares = {str(k): tuple(v) for k, v in app.squares.items()} if app.squares else None
    heroes = {r[0] for r in app.db.execute("SELECT id FROM heroes")}
    units = _units(app, row)
    names = pages.names_of(app.db, "unit", [t for _, t, _, _ in units if t])
    cards, team = [], []
    for kind, tid, slot, label in units:
        more = {"name": label, "title": label} if label else {}  # a unit with no id: its label, no portrait, no link
        if tid:
            cards.append(pages._tile(app, names, tid, None, heroes, pet=kind != "hero"))
        if squares and str(slot) in squares:
            team.append(pages._tile(app, names, tid, squares[str(slot)], heroes, pet=kind == "pet", **more))
    out = [f'<section class="stagecard copied"><p class="sub">Won {int(row["wins"])} of {int(row["seeds"])} test battles, '
           f'{e(_secs(row))} s on average</p>']
    if squares:
        foes = [pages._tile(app, enemy_names, u["tid"], u["cell"], heroes) for u in (lineup["units"] if lineup else [])]
        out.append(board.field_svg(foes, squares, team))
    out.append(board.team_html(cards, _artifact(app, pages, row)))
    if squares and len(team) < len(units):
        out.append(f'<p class="muted">This cache has no square for {len(units) - len(team)} of {len(units)} units of '
                   'this team: they are not drawn on the board.</p>')
    return "".join(out) + "</section>"


def _chips(app, pages, names, team):
    """One chip per hero, as `pages.saved_teams` draws them: the portrait, or the name where there is none."""
    amap, root = getattr(app, "art", None), getattr(app, "art_root", None)
    out = []
    for t in team:
        url = art.url(amap, root, "unit", t) if amap else None
        name = e(pages.plain_name(names, t))
        if url:
            out.append(f'<img class="chip" data-tid="{int(t)}" src="{e(url)}" alt="{name}" title="{name}" loading="lazy">')
        else:
            out.append(f'<span class="chip" data-tid="{int(t)}" title="{name}">{name}</span>')
    return "".join(out)


def _count(x):
    return "-" if x is None else str(int(x))


def _table(app, pages, played):
    """The played formations in file order: hero chips, wins, seconds, how often other players' copies won, a note
    (not an exact copy; a hired hero, and whether its hire has ended by the clock; how many of its test battles had
    engine errors)."""
    names = pages.names_of(app.db, "unit", [t for r in played for t in r["team"]])
    now = int(getattr(app, "ladder_now", None) or time.time())  # as modes_pages reads `app.modes_now`
    rows = []
    for r in played:
        ended = r["hire_ends"] is not None and r["hire_ends"] < now
        notes = ([] if r["exact"] else ["not an exact copy"]) + (
            ["hired hero, the hire has ended"] if ended else ["hired hero"] if r["hired"] else []) + (
            [f"engine errors: {int(r['errors'])} of {int(r['seeds'])} test battles did not finish"] if r["errors"] else [])
        rows.append(f'<tr><td>{_chips(app, pages, names, r["team"])}</td>'
                    f'<td class="n" data-label="Won">{int(r["wins"])} of {int(r["seeds"])}</td>'
                    f'<td class="n" data-label="Seconds">{e(_secs(r))}</td>'
                    f'<td class="n" data-label="Copied by others">{_count(r["copy_wins"])} of {_count(r["copy_tries"])}</td>'
                    f'<td>{e(", ".join(notes))}</td></tr>')
    return ('<table class="teams copied"><tr><th>Team</th><th class="n">Won</th><th class="n">Seconds</th>'
            '<th class="n">Copied by others</th><th></th></tr>' + "".join(rows) + "</table>")


def _why(rows):
    """`<words> (<count>)` for each case of rows that were not played, in the order of `gamelab.ladder.CASES`."""
    c = Counter(WHY.get(r["case"], OTHER_WHY) for r in rows)
    order = [WHY[k] for k in ladder.CASES if k in WHY] + [OTHER_WHY]
    return ", ".join(f"{w} ({c[w]})" for w in order if c[w])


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


def _stale(app, name, doc, login):
    """One line when no run has checked the file against the login the site holds (the file's login is earlier than the
    cache's, when the cache's `account_*` meta are this account's), else when it was played with another pack than the
    site's current one, else "". For a stage behind the account's position the first line gives no advice and names the
    file's login (`login`, in words). "" is not "up to date" (the module's text says what the site does not hold)."""
    inputs = doc["inputs"]
    meta = dict(app.db.execute("SELECT key, value FROM meta WHERE key IN ('account_name', 'account_login_ms')"))
    ms = str(meta.get("account_login_ms"))
    if meta.get("account_name") in (None, "", str(name)) and ms.isdigit() and inputs["login_ms"] < int(ms):
        if _behind(app.ladder_root, name, doc):
            return (f'<p data-stale="login">This stage is behind the account\'s position on its line: the file is of '
                    f"{e(login)}.</p>")
        return (f'<p data-stale="login">Not checked with the newest login the site holds ({e(levels.ms_text(int(ms)))}). '
                "Run the ladder again.</p>")
    pack = app.site.pack
    if pack and inputs["pack_hash"] != pack:
        return ('<p data-stale="pack">Out of date: these teams were played with another pack than the site holds. '
                "Run the ladder again.</p>")
    return ""


def panel_html(app, stage, lineup, enemy_names):
    """The stage page's "Copied teams" panel, or "" when `app.ladder_root` is not set or the stage has no valid file
    for the site's account (`app.site.name`). `lineup` is the stage's enemy lineup (None: none in the cache) and
    `enemy_names` its `pages.names_of` rows, as `pages.stage_page` holds them."""
    root = getattr(app, "ladder_root", None)
    if root is None:
        return ""
    name = getattr(app.site, "name", None)
    doc = load(root, name, stage)
    if doc is None:
        return ""
    from gamelab.web import pages  # it imports this module, inside `stage_page`
    rows = doc["formations"]
    played = [r for r in rows if r["case"] == "ok"]
    date = levels.ms_text(doc["inputs"]["login_ms"])
    login = "a login of unknown date" if date == "unknown" else f"the login of {date}"
    body = [f"<p>Teams other players passed this stage with, played with the heroes of {e(str(name))} as they were "
            f"at {e(login)}: copied, not searched. The heroes and their squares are the record owner's; the owner's "
            "hero builds, pets and artifact level are not copied. A test battle is one of "
            f"{len(doc['inputs']['seeds'])} seeds, not the game's seed.</p>", _stale(app, name, doc, login)]
    if doc["teams"]:
        body.append(_pick(app, pages, rows[0], lineup, enemy_names))
    if played:
        body.append(_table(app, pages, played))
    if doc["status"] == "none":
        body.append(f"<p>None of the {len(played)} teams won a test battle.</p>")
    elif doc["status"] == "unplayed":
        body.append(f"<p>None of the {len(rows)} stored teams can be fielded: {e(_why(rows))}.</p>")
    elif doc["status"] == "errors":
        body.append(f"<p>The test battles of this stage had engine errors: {sum(r['errors'] for r in played)} of "
                    f"{sum(r['seeds'] for r in played)} did not finish, so this result is incomplete.</p>")
    return pages.panel("copied", "Copied teams", "".join(body), len(played), doc["status"] in ladder.WINNING)
