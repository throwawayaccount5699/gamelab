"""The documents of the stage browser (WEB-1 step 7), `/line/<id>` and `/stage/<id>`: plain data that webui/src/pages/Line.jsx and
Stage.jsx draw, and the helpers that other pages share (names, seasons).

Labels. The stage-line kind and side are our labels from `tools.stage_lines` (the client has no English title for them,
not found in the game files), shown with their MEASURED or ASSUMED tag. `Stage.ChapterID` is shown as a zone group when the
cache has the `zone_groups` meta key (WEB-7): no client script reads the field (READ IN CODE, 37 `.ChapterID` reads, none on
`Stage`), its 3 values are keys of `ZoneGroup` (MEASURED), so "zone group" is our reading (ASSUMED) and the page says so;
the zone group's season is the stage's on only 4,325 of 10,825 stages (MEASURED), and the page says when it is not. An
older cache without the key shows "chapter <id>" as before. A unit whose name status is not `en` shows its codename and id, never its Chinese text.
Board (READ IN CODE hu_game_module1 `lua_oddRToBattlePosition`, see gamelab/sim/host.py): cells are odd-r offset hex
coordinates (col, row); the 13 player squares are the slot IDs' cells, one set for every group (MEASURED, build time).
"""
import datetime
import hashlib
import json
import math
import time

from gamelab.learn import budget
from gamelab.sim import search_key
from gamelab.web import art, board, levels, modes
from gamelab.web.data import _key

FILTERS = {"every": "every seed", "some": "some seeds", "nowinner": "no winner", "none": "none"}
STATUS_CLASS = {v: k for k, v in FILTERS.items()}
PAGE = 200
PLAN = "the stage plan"
PLAN_ROW = ("Stage plan", "The login it was played with. It changes when a new plan is made.")
PLAN_OLD = "It may name passed stages."
PLAN_OLDER = "Its team may be out of date."


def hosted(app):
    """The date text of a copy rendered for hosting (WEB-15, gamelab/web/export.py), None on the live site. A hosted page has
    no replay button, no live refresh and no note about one."""
    return getattr(app, "hosted", None)


def public(app):
    """Whether the page is for visitors of the hosted copy, who see the lore and the glossary only: it names no closed page."""
    return getattr(app, "public", False)


MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
HEAD_BASE = {"regular AFK": ("AFK", True), "regular Phantimal": ("Phantimal", True), "Season Apex": ("Apex", True),
             "Phantimal Apex": ("Phantimal Apex", False)}


def seasons(app):
    """{id text: row} from the `seasons` meta key (WEB-13); None when the cache has no such key."""
    row = app.db.execute("SELECT value FROM meta WHERE key='seasons'").fetchone()
    return None if row is None else json.loads(row[0])


def _when(ts):
    """The datetime of a stored time in UTC, None when it cannot be represented."""
    try:
        return datetime.datetime.fromtimestamp(int(ts), tz=datetime.timezone.utc)
    except (OverflowError, OSError, ValueError, TypeError):
        return None


def utc_text(ts):
    """`YYYY-MM-DD HH:MM UTC` of a stored time, or "?"."""
    d = _when(ts)
    return "?" if d is None else d.strftime("%Y-%m-%d %H:%M UTC")


def _day(ts):
    """`14 Nov 2023` (UTC) of a stored time; None without one, or for one that is no date."""
    d = None if ts is None else _when(ts)
    return d and f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def stage_heading(kind, number, stage, main):
    """`Season Phantimal Stage 1234`: our label for the line kind plus the stage number (WEB-13); `main` True or None
    adds no `Season ` prefix. No kind or no number: `Stage <stage id>`."""
    if not kind or number is None:
        return f"Stage {int(stage)}"
    base, prefix = HEAD_BASE.get(kind, (kind, False))
    return f'{"Season " if prefix and main is False else ""}{base} Stage {int(number)}'


def season_name(row):
    """The season's title and number as the game shows them, `Dawn Cup, Season 7`; None without a kept text."""
    return ", ".join(dict.fromkeys(t for t in ((row or {}).get("title"), (row or {}).get("name")) if t)) or None


def line_names(app):
    """{(season, line): (name, the season's name or None)}: the one name of each stage line, on every page."""
    rows = app.db.execute("SELECT DISTINCT season, line, kind FROM stages ORDER BY season, line").fetchall()
    known, alike, out = seasons(app) or {}, {}, {}
    for season, line, kind in rows:
        alike.setdefault((season, kind), []).append(line)
    for season, line, kind in rows:
        same = alike[season, kind]
        name = f"{HEAD_BASE.get(kind, (kind, 0))[0]} stages" if kind else "Stages"
        out[season, line] = (name + (f", line {same.index(line) + 1} of {len(same)}" if len(same) > 1 else ""), season_name(known.get(str(int(season)))))
    return out


def season_facts(season, known):
    """{"id", "name", "opens", "closes"} of a stage's season: the name every page gives it, and its dates as {"text", "iso"} (UTC), None without one."""
    row = known.get(str(int(season))) or {}

    def at(ts, after=0):
        d = _when(ts) if (ts or 0) > after else None
        return d and {"text": _day(ts), "iso": d.strftime("%Y-%m-%dT%H:%M:%SZ")}
    opens = at(row.get("open"))
    return {"id": int(season), "name": season_name(row), "opens": opens, "closes": opens and at(row.get("close"), row["open"])}


def stage_nav(app, stage, season, line, number, heading_of):
    """The nearest lower and higher stage ID of the same season and line, and the stage's place on its line, with the page of it that has the stage."""
    q = "SELECT stage, number, kind FROM stages WHERE season=? AND line=? AND stage{}? ORDER BY stage {} LIMIT 1"
    prev, nxt = (app.db.execute(q.format(*x), (season, line, stage)).fetchone() for x in (("<", "DESC"), (">", "ASC")))
    side = lambda r: r and {"href": f"/stage/{int(r[0])}", "title": heading_of(r)}  # noqa: E731
    return {"prev": side(prev), "next": side(nxt), "up": {
        "name": line_names(app)[season, line][0], "number": None if number is None else int(number),
        "of": app.db.execute("SELECT COUNT(*) FROM stages WHERE season=? AND line=?", (season, line)).fetchone()[0],
        "href": f"/line/{int(line)}" + ("" if number is None else f"?page={(int(number) - 1) // PAGE + 1}")}}


def line_label(kind, side, tag):
    if not kind:
        return "no stage line"
    return f"{kind}, {side} ({tag}; our label)"


ZONE_NOTE = "our reading of the stage row's ChapterID (ASSUMED: no client script reads it)"


def zone_groups(app):
    """{id text: {"name", "status", "season"}} from the `zone_groups` meta key; None when the cache has no such key."""
    row = app.db.execute("SELECT value FROM meta WHERE key='zone_groups'").fetchone()
    return None if row is None else json.loads(row[0])


def chapter_facts(chapter, zones, season=None):
    """{"id", "state", "text"} of a stage's `chapter` field; see the label table in docs/web/README.md (WEB-7). `state` is None where it is
    no zone group, else whether the group's season is the stage's: `same`, `other` or `unknown`."""
    if chapter is None:
        return {"id": None, "state": None, "text": "no chapter id"}
    out = {"id": int(chapter), "state": None}
    if zones is None:
        return {**out, "text": f"chapter {int(chapter)}"}
    z = zones.get(str(int(chapter)))
    if z is None:
        return {**out, "text": f"chapter id {int(chapter)} (not a zone group id)"}
    text = f"zone group {z['name']} (id {int(chapter)})" if z.get("name") else f"zone group {int(chapter)} (name not translated in the language table)"
    zs = z.get("season")
    if season is None or zs is None:
        return {**out, "state": "unknown", "text": text}
    if int(zs) == int(season):
        return {**out, "state": "same", "text": text}
    return {**out, "state": "other", "text": f"{text}; a zone group of season {int(zs)}, this stage is season {int(season)}"}


def plain_name(names, tid):
    """The English name of a unit, or `an unnamed unit`: never a codename or an id."""
    from gamelab.web import extra_units  # a turret or an illusion has a name of its own, even where the cache names it as its hero (WEB-12)
    fixed = extra_units.fixed_name(tid)
    if fixed:
        return fixed
    row = names.get(tid)
    return row[0] if row and row[1] == "en" and row[0] else "an unnamed unit"


def unit_label(names, tid):
    """English name when the status is en, else the codename and id; never the stored Chinese text."""
    row = names.get(tid)
    if row and row[1] == "en" and row[0]:
        return f"{row[0]} (id {tid})"
    if row and row[2]:
        return f"{row[2]} (id {tid})"
    return f"unit {tid}"


def names_of(db, kind, ids):
    ids = sorted({int(i) for i in ids if i is not None})
    if not ids:
        return {}
    got = db.execute(f"SELECT id, name, status, codename FROM names WHERE kind=? AND id IN ({','.join('?' * len(ids))})",
                     (kind, *ids))
    return {r[0]: (r[1], r[2], r[3]) for r in got}


def page_links(last):
    """The pages a pager links to by number: all of a short list, else the first, the last and every tenth."""
    return range(1, last + 1) if last < 10 else sorted({1, last, *range(10, last, 10)})


def pager(page, last, href):
    """What parts/Pager.jsx draws, with `page_links`. `href` gives the address of a page."""
    return {"page": page, "last": last, "previous": href(page - 1) if page > 1 else None, "next": href(page + 1) if page < last else None,
            "jumps": [{"page": n, "href": href(n)} for n in page_links(last)]}


def line_doc(app, line, query):
    """The page `/line/<id>`: the run of a line's stages, opened where the owner stands. None for no such line."""
    rows = app.db.execute("SELECT stage, season, number, kind, side, side_tag, chapter FROM stages WHERE line=? "
                          "ORDER BY number, stage", (line,)).fetchall()
    if not rows:
        return None
    from gamelab.web import home, modes_pages, push as push_plan, upgrades  # they import this module
    now, status = modes_pages._now(app), app.site.statuses()
    word = lambda r: STATUS_CLASS[status.get(r[0], "none")]  # noqa: E731
    flt = query.get("filter", [""])[0]
    flt = flt if flt in FILTERS else "all"
    shown = [r for r in rows if flt in ("all", word(r))]
    places, login, made = home._places(app, now)
    place = places.get(line, {"next": None, "reach": None, "meter": None, "team": []})
    follows, reach = place["next"], place["reach"]
    goal = next((r for r in rows if follows is not None and r[2] == follows), None)
    last = max(1, math.ceil(len(shown) / PAGE))
    try:
        page = int(query["page"][0])
    except (KeyError, ValueError):  # not asked for: the page that has the next stage
        page = shown.index(goal) // PAGE + 1 if goal in shown else 1
    page = min(max(1, page), last)
    here = f"/line/{int(line)}?" + (f"filter={flt}&" if flt != "all" else "")
    name, season = line_names(app)[rows[0][1], line]
    zones = zone_groups(app)
    labels = [chapter_facts(c, zones, s)["text"] for c, s in sorted({(r[6], r[1]) for r in rows}, key=lambda c: (c[0] is None, c[0] or 0, c[1]))]
    plan = push_plan.line_facts(app, line)
    say = home._Say(app, now)
    newest = upgrades.latest_login(app, str(getattr(app.site, "name", None) or ""))
    fresh = home._fresh(say, {"login": login, "newest": newest and newest // 1000, "plan": plan and push_plan.login(plan), "has_plan": bool(plan), "made": made,
                              "reasons": [{"about": "login", "text": PLAN_OLD}] if plan and plan["stale"] == "login" else []},
                        app.banners, sources=("your place", PLAN), rows_of=(home.ROWS[0], PLAN_ROW))
    counts = {k: sum(word(r) == k for r in rows) for k in FILTERS}
    return {"page": "Line", "title": f"{name}, page {page} of {last}" if last > 1 else name, "banners": [], "props": {
        "hosted": say.hosted, "account": home._label(str(getattr(app.site, "name", None) or "")), "name": name, "season": season, "fresh": fresh,
        "place": "next" if goal else "passed" if line in places and follows is None else "unknown",
        "next": goal and {"number": int(goal[2]), "href": f"/stage/{int(goal[0])}"}, "reach": reach, "meter": place["meter"], "team": place["team"],
        "keys": [{"state": k, "count": len(rows) if k == "all" else counts[k], "on": k == flt,
                  "href": f"/line/{int(line)}?" + (f"filter={k}" if k != "all" else "page=1")} for k in ("all", *FILTERS)],
        "shown": len(shown), "pager": pager(page, last, lambda n: f"{here}page={n}") if last > 1 else None,
        "cells": [{"href": f"/stage/{int(r[0])}", "number": None if r[2] is None else int(r[2]), "state": word(r), "next": r == goal}
                  for r in shown[(page - 1) * PAGE: page * PAGE]],
        "plan": plan and push_plan.shown(plan, say),
        "details": [*app.banners, f"Line {int(line)}, season {int(rows[0][1])}: {line_label(*rows[0][3:6])}.", *(f"{x}." for x in labels),
                    *([f"Zone group: {ZONE_NOTE}."] if zones is not None and any(x.startswith("zone group") for x in labels) else []),
                    *(plan["details"] if plan else [])]}}


# ---- the teams and the enemies of a stage
def tile_name(names, tid):
    """The name a unit has on a page: the English name when the status is en, else `an unnamed unit` (never a codename, an id or the Han
    text; those are in the closed About fold)."""
    return plain_name(names, tid)


def _tile(app, names, tid, cell=None, heroes=()):
    """What a page draws of a unit: name, portrait and faction URLs (None without the art map or the file), a link to the hero page for a
    hero the cache has."""
    root, amap = getattr(app, "art_root", None), getattr(app, "art", None)
    from gamelab.web import extra_units  # the cache gives both twins the pair's name: a tile says which one it is (WEB-13)
    name = extra_units.TWINS[tid]["name"] if tid in extra_units.TWINS else tile_name(names, tid)
    unit = {"tid": tid, "name": name,
            "face": art.url(amap, root, "unit", tid) if amap else None,
            "fac": art.url(amap, root, "faction", tid) if amap else None}
    if cell is not None:
        unit["cell"] = tuple(cell)
    if tid in heroes:
        unit["href"] = f"/hero/{int(tid)}"
    return unit


def hero_facts(app, tids):
    """{hero: what parts/Team.jsx draws of it}: the name, the portrait and the link to its page."""
    names = names_of(app.db, "unit", tids)
    known = {r[0] for r in app.db.execute("SELECT id FROM heroes")}
    out = {}
    for t in dict.fromkeys(tids):
        tile = _tile(app, names, t, None, known)
        out[t] = {"id": int(t), "name": plain_name(names, t), "face": tile["face"], "href": tile.get("href")}
    return out


def _half(tid):
    from gamelab.web import extra_units
    return extra_units.TWINS.get(tid, {}).get("half")


def unit_facts(app, units, own=None):
    """The units of a team as parts/Formation.jsx draws them, numbered in their order, from rows (kind, id, slot[, label]). `own`: {hero:
    (level, frame URL)}. `cell` is None for a unit without a saved square, or one that the cache does not have; the `label` stands for a
    unit without an id."""
    names = names_of(app.db, "unit", [u[1] for u in units])
    known = {r[0] for r in app.db.execute("SELECT id FROM heroes")}
    squares, out = {str(k): list(v) for k, v in (app.squares or {}).items()}, []
    for n, (kind, tid, slot, *label) in enumerate(units, 1):
        tile = _tile(app, names, tid, None, known)
        level, frame = (own or {}).get(tid, (None, None)) if kind == "hero" else (None, None)
        out.append({"id": int(tid), "kind": kind, "name": label[0] if label and label[0] else tile["name"], "face": tile["face"], "half": _half(tid),
                    "faction": tile["fac"], "frame": frame, "level": level, "href": tile.get("href"), "number": n,
                    "square": None if slot is None else int(slot), "cell": None if slot is None else squares.get(str(slot))})
    return out


def _letters(n):
    """A, B .. Z, AA: the marks of the enemies, so that none is taken for the number of an own unit."""
    return (_letters(n // 26 - 1) if n > 25 else "") + chr(65 + n % 26)


IN_ROW = ("HP", "ATK")  # the stats that stand in the enemy's own line


def stat_facts(attrs, attribs):
    """{"stats": [{"name", "value"}], "zeros": [name], "hidden"}: an enemy's stats a player can name, one row a name. A stat shows only when
    the cache has an English client name for its key; keys that share a name (the PvP, PvE and `IgnUnctrl` variants) show the shortest key once,
    so no two labels are equal; every other key is counted in `hidden` and never printed. Health and attack stand in the enemy's line."""
    from gamelab.web import hero_pages
    best = {}
    for k in sorted(attribs):
        tips = ((attrs.get(k) or {}).get("tips")) or {}
        label = tips.get("en") if tips.get("status") in hero_pages.SHOWN else None
        if label and (label not in best or (len(k), k) < (len(best[label]), best[label])):
            best[label] = k
    named = [(label, attribs[k]) for label, k in sorted(best.items(), key=lambda kv: kv[1]) if k not in IN_ROW]
    return {"stats": [{"name": label, "value": board.short(v) if abs(v or 0) >= 1000 else board.full(v)} for label, v in named if v != 0],
            "zeros": [label.rstrip(".") for label, v in named if v == 0], "hidden": len(attribs) - len(best)}


def foe_facts(app, units):
    """The enemies of a stage, each with the letter that marks it on the board and in the lists."""
    from gamelab.web import hero_pages  # it imports this module
    names, attrs = names_of(app.db, "unit", [u["tid"] for u in units]), hero_pages.load_attrs(app.db)
    known, out = {r[0] for r in app.db.execute("SELECT id FROM heroes")}, []
    for n, u in enumerate(units):
        tile, attribs = _tile(app, names, u["tid"], None, known), u.get("attribs") or {}
        out.append({"mark": _letters(n), "id": int(u["tid"]), "name": tile["name"], "face": tile["face"], "half": _half(u["tid"]), "faction": tile["fac"],
                    "href": tile.get("href"), "cell": list(u["cell"]), "level": _fmt(u["level"]), "health": board.short(u["hp"]),
                    "attack": board.short(attribs.get("ATK")), **stat_facts(attrs, attribs)})
    return out


LEVELS_RUN = "run `.venv/bin/python -m tools.web account CAPTURES...`"
PICTURE_WAIT = 1.5  # seconds a page waits for its picture (MEASURED: a drawing takes 0.21 s median)
SQUARES_FROM = {"battle": "the stored battles", "winner": "the result's own squares",
                "template": "the formation the search started from"}
PETS_FROM = {"battle": "from the stored battles", "result": "on the result's own squares",
             "rule": "by the stage's rule, on the square a search starts it on",
             "template": "from the formation the search started from", "none": "none fought"}


def _levels_text(got):
    """The one paragraph under the team: (source tag, text) by the four sources of `levels.team` (WEB-10)."""
    src, date = got["source"], levels.ms_text(got["login_ms"])
    head = "Levels and quality frames: "
    if src == "battle":
        if got.get("what_if"):
            tail = (f" (a what-if: the roster of the login of {date} with upgrades applied)" if got["login_ms"] is not None
                    else " (a what-if: a roster with upgrades applied)")
        else:
            tail = f" (roster of the login of {date})" if got["login_ms"] is not None else ""
        return src, f"{head}the hero records this team was played with, from its stored battles{tail}."
    if src == "login":
        return src, f"{head}the roster of the login this team's result file names ({date})."
    if src == "captures":
        n = int(got["logins"])
        if n == 1:
            return src, f"{head}the roster of the 1 login in the captures this team's result file lists ({date})."
        return src, (f"{head}the roster of the {n} logins in the captures this team's result file lists, which agree for "
                     f"these heroes (newest {date}).")
    return "newest", f"{head}the newest login's ({date}), not the levels this team was played at: {got['why']}."


def team_levels(app, best, rule):
    """WEB-10: which hero records the drawn team was played with. {"heroes": {tid: (level text or None, frame URL or None)},
    "source": the `data-levels` tag, "text": the paragraph} for a team with heroes; None when there is no team or no hero.
    The login list is read here, once per drawn team (`levels.load` parses a JSON document, and only the stages with a saved
    winner draw a team), not once per page. A hero with no record is absent from `heroes`. A rule with no season-growth
    flag in the login list draws nothing: neither level nor frame. A cache with no art map draws neither (and no paragraph)."""
    if not best:
        return None
    m = best["match"]
    order = [t for kind, t, _ in m["units"] if kind == "hero"]
    if not order:
        return None
    amap, root = getattr(app, "art", None), getattr(app, "art_root", None)
    lv = getattr(app, "levels_cache", None) or levels.load(app.db)
    if hosted(app):  # WEB-15: a copy has a page per saved team, and its cache does not change
        app.levels_cache = lv
    if lv is None:
        return {"heroes": {}, "source": "none", "text": f"No levels: the cache has no login list: {LEVELS_RUN}."}
    if rule not in lv.use_ep:
        shown = "?" if rule is None else int(rule)
        return {"heroes": {}, "source": "none",
                "text": f"No levels: the login list has no season-growth flag for attribute rule {shown}: {LEVELS_RUN} again."}
    got = levels.team(lv, (best.get("entry") or {}).get("inputs"), order, m.get("hero_blobs"))
    if got["source"] is None:
        return None
    base = amap.get("level_base") if amap else None
    out = {}
    for tid, rec in got["heroes"].items():
        out[tid] = (levels.shown(rec, rule, lv, base),
                    art.url(amap, root, "frame", rec["quality"]) if amap else None)
    source, text = _levels_text(got)
    return {"heroes": out, "source": source, "text": text if amap else None, "login_ms": got.get("login_ms")}


def _fmt(v):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.6g}"
    return str(v)


def team_token(file, rank):
    """The opaque name of one saved team in a link and in the Saved teams table: 12 hex digits of a hash of its file and rank."""
    return hashlib.sha1(f"{file}\n{int(rank)}".encode("utf-8")).hexdigest()[:12]


def pick_team(app, data, query):
    """(candidate, ok) for the stage page's `?file=<name>&rank=<n>` (the replay API's keys). No key: the best team. Both
    keys naming a saved candidate: that team (with its `match`). Anything else is not ok: one key alone, an unknown file, a
    rank that is not a positive integer (at most 9 digits: `int` refuses thousands of them) or is past the end, or keys on a stage with no candidates. A repeated key takes its
    first value. `query` is `parse_qs` output; None is no keys."""
    query = query or {}
    file, rank = (query.get("file") or [None])[0], (query.get("rank") or [None])[0]
    team = (query.get("team") or [None])[0]
    if team is not None:  # `?team=<token>` (the Saved teams links): one key alone, naming a candidate by its opaque token
        if file is not None or rank is not None:
            return None, False
        hit = next((c for c in data["candidates"] if team_token(c["file"], c["winner"]["rank"]) == team), None)
        if hit is None:
            return None, False
        file, rank = hit["file"], str(hit["winner"]["rank"])
    if file is None and rank is None:
        return data["best"], True
    if file is None or rank is None or not (rank.isascii() and rank.isdigit() and rank[0] != "0" and len(rank) <= 9):
        return None, False
    cand = next((c for c in data["candidates"] if c["file"] == file and c["winner"]["rank"] == int(rank)), None)
    if cand is None:
        return None, False
    if cand is data["best"] or cand["file"] == data["best"]["file"] and cand["winner"]["rank"] == data["best"]["winner"]["rank"]:
        return data["best"], True
    return dict(cand, match=app.site.match(cand["entry"], cand["winner"]), card_order=list(cand["winner"]["order"])), True


def saved_teams(app, stage, data, drawn):
    """A row for each saved team: its heroes, the three values that decide which is best, and the address of its own view (its token, no file
    name)."""
    cands = data["candidates"]
    heroes, out = hero_facts(app, [t for c in cands for t in c["winner"]["order"]]), []
    for c in cands:
        w = c["winner"]
        token = team_token(c["file"], w["rank"])
        out.append({"token": token, "drawn": drawn is not None and c["file"] == drawn["file"] and w["rank"] == drawn["winner"]["rank"],
                    "href": f"/stage/{int(stage)}?team={token}", "heroes": [heroes[t] for t in w["order"]], **_result(c)})
    return out


def _result(c):
    """What a saved team did in its test battles. `checked`: the wins when they were run again on the game of today, None before.
    `part`: how many teams its search played, None when it played every one."""
    secs = search_key.secs(c["winner"])
    return {"won": int(c["saved_wins"]), "of": int(c["seeds"]), "checked": int(c["now"]["wins"]) if c["now"] else None,
            "secs": None if secs is None else f"{secs:.1f}", "damage": modes.damage_text(c["damage"]),
            "part": budget.played(c["entry"].get("doc", {}).get("searched")) or None}


def artifact_of(app, best):
    """The drawn team's artifact as the card and the Best team panel show it: {"state", "id", "name", "level"}. `state`
    `known` (the winner's, else the run's artifact pair: name English or `artifact <id>`), `none` (a stored battle records no
    artifact) or `unknown` (the team was saved before artifacts were recorded: no winner artifact and no run's pair)."""
    w, m = best["winner"], best["match"]
    pair = (w["artifact"], w["level"]) if w["artifact"] is not None else m.get("template")
    if pair is None:
        return {"state": "unknown", "id": None, "name": "not recorded", "level": None}
    if pair[0] is None:
        return {"state": "none", "id": None, "name": "none", "level": None}
    row = names_of(app.db, "artifact", [pair[0]]).get(pair[0])
    return {"state": "known", "id": pair[0], "level": pair[1],
            "name": row[0] if row and row[1] == "en" and row[0] else f"artifact {int(pair[0])}"}


def _artifact(app, best, drawn):
    """{"text", "icon"} of the team's artifact. `drawn` is the one on its picture: the search's formation names it where the result does not."""
    af = artifact_of(app, best)
    amap = getattr(app, "art", None)
    if af["state"] == "unknown" and drawn and drawn["id"] is not None:
        row = names_of(app.db, "artifact", [drawn["id"]]).get(drawn["id"])
        named = row[0] if row and row[1] == "en" and row[0] else "An artifact without a name yet"
        return {"text": f"{named}{', level ' + str(drawn['level']) if drawn['level'] else ''}, from the formation the search started from. The result does not say its own.",
                "icon": art.url(amap, app.art_root, "fairy", drawn["id"]) if amap else None}
    if af["state"] != "known":
        return {"text": {"none": "No artifact", "unknown": "Artifact not recorded"}[af["state"]], "icon": None}
    return {"text": af["name"][:1].upper() + af["name"][1:] + (f", level {af['level']}" if af["level"] else ""),
            "icon": art.url(amap, app.art_root, "fairy", af["id"]) if amap else None}


def _searched(data):
    """(when the drawn best team was searched, when the other one was) as words, None for a search from before they were dated. The time stands
    with the date when both fall on one day."""
    at = [data["searched"].get(data["best"]["file"]), data["other"]["at"]]
    days = [_day(x) for x in at]
    clock = days[0] is not None and days[0] == days[1]
    return [d and d + (f", {_when(x):%H:%M} UTC" if clock else "") for d, x in zip(days, at)]


def _picture_note(pic):
    if pic["state"] == "none":
        return f"No picture: {pic['why'].rstrip('.')}."
    info = pic["info"]
    return f"Picture: squares from {SQUARES_FROM[info['squares']]}; camp pet {PETS_FROM[info['pets']]}; hero records from {info['records']}."


def _about_season(season, known):
    row = (known or {}).get(str(int(season)))
    if known is None:
        return f"Season {int(season)}. This cache has no season names: run `.venv/bin/python -m tools.web build --part stages`."
    if row is None:
        return f"Season {int(season)} has no row in this cache."
    t = lambda v: utc_text(v) if v else "none"  # noqa: E731
    return (f"Season ID {int(season)}: name {row.get('name') or 'not kept'}, title {row.get('title') or 'not kept'}; "
            f"OpenTs {t(row.get('open'))}, CloseTs {t(row.get('close'))}, ClientCloseTs {t(row.get('client_close'))}.")


def _about_team(app, best):
    """What the closed fold says of the drawn team: its files, seeds, engines, and the match to the stored battles."""
    m, w, now = best["match"], best["winner"], best["now"]
    names = names_of(app.db, "unit", w["order"])
    eng = m.get("run_engine")
    return [f"Team (placed order): {', '.join(unit_label(names, t) for t in w['order'])}.",
            f"Saved: {int(best['saved_wins'])} of {int(best['seeds'])} seeds won"
            f"{f', engine {eng}' if eng else ', saved before the history store (engine unknown)'}; file {best['file']}.",
            f"Seed list: {', '.join(str(x) for x in best['entry']['inputs'].get('seed_list') or [])}.",
            f"Now (current engine {app.site.engine}): " + (f"{int(now['wins'])} of {int(best['seeds'])} seeds won ({now['source']})." if now
                                                           else "not checked on this engine."),
            f"Match to stored battles: {m['verdict']}." if m["verdict"] == "matched" else f"Not replayable: {m['reason'] or ''}."]


def stage_doc(app, stage, query=None):
    """The page `/stage/<id>`: what wins the stage, on its squares, and why. None for no such stage, view or team."""
    row = app.db.execute("SELECT stage, season, line, number, kind, side, side_tag, grp, rule, chapter FROM stages "
                         "WHERE stage=?", (stage,)).fetchone()
    if row is None:
        return None
    _, season, line, number, kind, side, side_tag, grp, rule, chapter = row
    query = query or {}
    view = (query.get("view") or [None])[0]  # absent: the picture view
    if view not in (None, "board"):
        return None
    data = app.site.stage(stage)
    best, ok = pick_team(app, data, query)  # the drawn team: the best one unless the address names another
    if not ok:
        return None
    from gamelab.web import home, ladder, modes_pages, push as push_plan, stage_cards, upgrades  # they import this module
    got = app.db.execute("SELECT json FROM enemies WHERE stage=?", (stage,)).fetchone()
    lineup = sorted(json.loads(got[0])["units"], key=lambda u: (u["cell"][0], u["cell"][1], u["tid"])) if got else None
    known = seasons(app)
    main = ((known or {}).get(str(int(season))) or {}).get("main")
    heading = stage_heading(kind, number, stage, main)
    # WEB-15: a picture for every saved team would pass the host's file limit, so a hosted copy draws the two of the plain page
    pictured = {team_token(c["file"], c["winner"]["rank"]) for c in (data["best"], (data["other"] or {}).get("cand")) if c}
    # one budget for the page's pictures: the page lock is held while waiting and one thread draws. The board view shows none
    left, about, here = 0 if view == "board" else PICTURE_WAIT, [], f"/stage/{int(stage)}"

    def card(cand, tag, searched, named, notes):
        """One team as the page draws it: its picture, else its board, and the list of its units."""
        nonlocal left
        token, info = team_token(cand["file"], cand["winner"]["rank"]), team_levels(app, cand, rule)
        own = (info or {}).get("heroes", {})  # the picture shows the levels the list shows, and none where it shows none
        if hosted(app) and token not in pictured:
            pic = {"state": "none", "url": None, "why": "the hosted copy draws only the best team and the other search's", "info": None}
        else:
            started = time.monotonic()
            pic = stage_cards.shown(app, stage, cand, cand["match"], heading, {t: own.get(t, (None, None))[0] for k, t, _ in cand["match"]["units"] if k == "hero"},
                                    f"{stage}|{token}", left)
            left = 0 if pic["state"] == "drawing" else max(0, left - (time.monotonic() - started))
        units, no_pet = stage_cards.board_units(app, cand, cand["match"])
        looks = (pic["info"] or {}).get("looks", {})
        units = [{**u, **({k: looks[u["id"]][k] for k in ("tier", "charm")} if u["id"] in looks else {})} for u in unit_facts(app, units, own)]
        shown = None if view == "board" or pic["state"] == "none" else {"state": pic["state"], "url": pic["url"]}
        address = lambda *more: here + ("?" if (q := [*more, *([f"team={token}"] if named else [])]) else "") + "&".join(q)  # noqa: E731
        played = info and info["source"] in ("battle", "login", "captures") and levels.ms_text(info.get("login_ms")) != "unknown"
        if missing := sum(u["cell"] is None for u in units):
            notes.append("This cache has no squares row, so the team is not drawn on the board: run `.venv/bin/python -m tools.web build --part stages` to save it."
                         if app.squares is None and not getattr(app, "squares_key", True) else
                         f"Squares not saved for {missing} of {len(units)} units of this team: they are not drawn on the board.")
        return {"tag": tag, "searched": searched, "token": token, **_result(cand), "played": _day(info["login_ms"] // 1000) if played else None,
                "picture": shown, "units": units, "records": None if played else (pic["info"] or {}).get("footer"), "artifact": _artifact(app, cand, (pic["info"] or {}).get("artifact")), "no_pet": no_pet is not None,
                "template": bool(shown and shown["state"] == "ready" and pic["info"]["squares"] == "template"),
                "board_href": address("view=board") if shown and shown["state"] == "ready" else None,
                "picture_href": address() if view == "board" and pic["state"] != "none" else None,
                "href": f"{here}?team={token}"}, info, pic

    cards, own_levels, notes, pic_notes = [], None, [], {"picture": None, "other_picture": None}
    keyed, other = any(k in query for k in ("team", "file", "rank")), data["other"]
    if best:
        dates = _searched(data) if other else (None, None)
        if best is not data["best"]:
            tag = "same" if _key(best["winner"]) == _key(data["best"]["winner"]) else "saved"
        else:
            tag = "alone" if not other else "updated" if other["relation"] == "earlier" else "best"
        top, info, pic = card(best, tag, dates[0] if best is data["best"] else None, keyed, notes)
        cards.append(top)
        own_levels = {"source": info["source"], "text": info["text"]} if info and info["text"] else None
        pic_notes["picture"] = _picture_note(pic)
        if other and view is None and not keyed:  # WEB-13: the other search's team under the best, as its own view draws it
            cand = dict(other["cand"], match=app.site.match(other["cand"]["entry"], other["cand"]["winner"]))
            second, _info, pic = card(cand, other["relation"], dates[1], True, [])  # the lines that explain it are its own view's
            cards.append(second)
            if pic["state"] == "none":
                pic_notes["other_picture"] = f"No picture of the other formation: {pic['why'].rstrip('.')}."
    if getattr(app, "art", None) is None:
        notes.append("This cache has no portrait map: run `.venv/bin/python -m tools.web build --part stages` to draw portraits.")
    say = home._Say(app, modes_pages._now(app))
    plan, copied = push_plan.stage_facts(app, stage), ladder.stage_facts(app, stage)
    zone = chapter_facts(chapter, zone_groups(app), season)
    login = upgrades.latest_login(app, str(getattr(app.site, "name", None) or ""))
    login = login and login // 1000
    fresh = home._fresh(say, {"login": login, "newest": login, "plan": plan and push_plan.login(plan), "has_plan": bool(plan),
                              "made": login, "reasons": [{"about": "login", "text": PLAN_OLDER}] if plan and plan["stale"] == "login" else []},
                        app.banners, sources=("your heroes", PLAN), rows_of=(("Your heroes", "The login that this site has your heroes from."), PLAN_ROW))
    about += [f"{line_label(kind, side, side_tag)}; stage {'?' if number is None else int(number)} of line {int(line)}; stage ID {int(stage)}; season "
              f"{int(season)}; {zone['text']}; battle group {int(grp)}, attribute rule {int(rule)}.",
              *([f"Zone group: {ZONE_NOTE}."] if zone["state"] else []), _about_season(season, known), "The heading's line title is our label."]
    if lineup is not None:
        labels = names_of(app.db, "unit", [u["tid"] for u in lineup])
        about.append("Enemy ids and cells: " + "; ".join(f"{unit_label(labels, u['tid'])} at {u['cell'][0]}, {u['cell'][1]}" for u in lineup) + ".")
    about += _about_team(app, best) if best else []
    about += [f"Replay is off: {data['replay_off']}"] if data["replay_off"] else []
    about += [*notes, *(text for x in (plan, copied) if x for text in x["details"]), *app.banners]
    m = best and best["match"]
    view_of = "" if view is None else ", board"
    return {"page": "Stage", "title": heading + ("" if not keyed or not best or best is data["best"] else ", a saved team") + view_of, "banners": [], "props": {
        "hosted": say.hosted, "account": home._label(str(getattr(app.site, "name", None) or "")), "refresh": None if say.hosted else 2 if any((c["picture"] or {}).get("state") == "drawing" for c in cards) else 30,
        "stage": int(stage), "heading": heading, "season": season_facts(season, known or {}), "nav": stage_nav(
            app, stage, season, line, number, lambda r: stage_heading(kind, r[1], r[0], main)),
        "fresh": fresh, "state": STATUS_CLASS[data["status"]], "part": budget.played(data["partial"]) or None, "squares": sorted([list(c) for c in {tuple(v) for v in (app.squares or {}).values()}]),
        "foes": None if lineup is None else foe_facts(app, lineup), "cards": cards,
        "battles": [{"won": r["result"] == 1, "damage": modes.damage_text(r["damage"]), "secs": _fmt(r["battle_secs"])}
                    for r in sorted(m["rows"], key=lambda r: str(r["seed"]))] if best else [],
        "again": None if not best else ("hosted" if hosted(app) else "ready") if m["replay"] else "off" if data["replay_off"] else "unstored" if m["verdict"] in ("no run", "missing")
        else "differs", "best_href": here if best and best is not data["best"] else None,
        "teams": saved_teams(app, stage, data, best), "plan": plan and push_plan.shown(plan, say), "copied": copied and push_plan.shown(copied, say),
        "results": [{"battles": int(x["seeds"]), "teams": int(x["winners"]), "searched": _day(data["searched"].get(x["file"]))} for x in data["entries"]],
        "about": {"zone": {"id": zone["id"], "state": zone["state"]} if zone["state"] else None, "lines": about, "levels": own_levels, **pic_notes,
                  "files": [{"file": x["file"], "seeds": int(x["seeds"]), "winners": int(x["winners"]),
                             "phase1": "unusable stage document" if x["bad_doc"] else _phase1(x["phase1"])} for x in data["entries"]]}}}


def _phase1(p):
    if not isinstance(p, dict):
        return "-"
    return f"{p.get('battles', '?')} battles, {p.get('wins', '?')} wins, {p.get('host_errors', '?')} host errors"
