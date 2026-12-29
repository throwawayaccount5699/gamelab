"""HTML of the stage browser (WEB-1 step 7): index, line grid, stage page. Every game-derived string goes through
`html.escape`; no JavaScript, no inline style attributes (the server's Content-Security-Policy forbids them).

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
import html
import json
import math
import time

from gamelab.web import art, board, levels
from gamelab.web.data import _key

e = html.escape
FILTERS = {"every": "every seed", "some": "some seeds", "nowinner": "no winner", "none": "none"}
STATUS_CLASS = {v: k for k, v in FILTERS.items()}
STATUS_LABEL = {"every seed": "won every seed", "some seeds": "won some seeds",
                "no winner": "searched, no winner", "none": "not searched"}
PAGE = 200


def layout(title, body, banners=(), head=None):
    top = "".join(f'<div class="banner">{e(b)}</div>' for b in banners)
    return ('<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{e(title)}</title>"
            '<link rel="stylesheet" href="/static/site.css"></head><body>'
            '<nav><a href="/today">Today</a><a href="/">Stage lines</a><a href="/heroes">Heroes</a><a href="/stats">Stats</a><a href="/glossary">Glossary</a><a href="/lore">Lore</a><a href="/synergy">Synergy</a><a href="/guide">Guide</a><a href="/modes">Modes</a><a href="/account">My roster</a><a href="/upgrades">Upgrades</a>'
            '<form class="search" method="get" action="/search" role="search"><input type="search" name="q" maxlength="200" '
            'placeholder="Search" aria-label="Search the site\'s text"></form></nav>'
            f"{top}{head if head is not None else f'<h1>{e(title)}</h1>'}{body}</body></html>\n")


def hosted(app):
    """The date text of a copy rendered for hosting (WEB-15, gamelab/web/export.py), None on the live site. A hosted page has
    no replay button, no live refresh and no note about one."""
    return getattr(app, "hosted", None)


def public(app):
    """Whether the page is for visitors of the hosted copy, who see the lore and the glossary only: it names no closed page."""
    return getattr(app, "public", False)


REPLAY_NOTE = "Replays run on the Mac's site."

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


def _time_tag(d):
    return (f'<time datetime="{d.strftime("%Y-%m-%dT%H:%M:%SZ")}" title="{d.strftime("%Y-%m-%d %H:%M")} UTC">'
            f'{d.day} {MONTHS[d.month - 1]} {d.year}</time>')


def season_line(season, seasons):
    """`<p class="season">` of the stage page: the season's title and name from the cache's `seasons` key and its dates
    (UTC), or `Season id N` when the cache has no kept text for it."""
    row = (seasons or {}).get(str(int(season)))
    title, name = (row.get("title") or "", row.get("name") or "") if row else ("", "")
    if title and name and title != name:
        text = f"<b>{e(title)}</b> ({e(name)})"
    elif title or name:
        text = f"<b>{e(title or name)}</b>"
    else:
        text = e(f"Season id {int(season)}")
    dates = ""
    if row:
        o = _when(row["open"]) if (row.get("open") or 0) > 0 else None
        if o is not None:
            c = _when(row["close"]) if (row.get("close") or 0) > row["open"] else None
            dates = (f'<span class="dates">{_time_tag(o)} to {_time_tag(c)}</span>' if c is not None
                     else f'<span class="dates">from {_time_tag(o)}</span>')
    return f'<p class="season" data-season="{int(season)}">{text}{dates}</p>'


def stage_heading(kind, number, stage, main):
    """`Season Phantimal Stage 1234`: our label for the line kind plus the stage number (WEB-13); `main` True or None
    adds no `Season ` prefix. No kind or no number: `Stage <stage id>`."""
    if not kind or number is None:
        return f"Stage {int(stage)}"
    base, prefix = HEAD_BASE.get(kind, (kind, False))
    return f'{"Season " if prefix and main is False else ""}{base} Stage {int(number)}'


def stage_nav(app, stage, season, line, number, heading_of):
    """The Back, line and Next controls: the nearest lower and higher stage ID of the same season and line."""
    q = "SELECT stage, number, kind FROM stages WHERE season=? AND line=? AND stage{}? ORDER BY stage {} LIMIT 1"
    count = app.db.execute("SELECT COUNT(*) FROM stages WHERE season=? AND line=?", (season, line)).fetchone()[0]
    prev = app.db.execute(q.format("<", "DESC"), (season, line, stage)).fetchone()
    nxt = app.db.execute(q.format(">", "ASC"), (season, line, stage)).fetchone()

    def side(row, rel, label):
        if row is None:
            return f'<span class="{rel} off" aria-disabled="true">{label}</span>'
        return f'<a class="{rel}" rel="{rel}" href="/stage/{int(row[0])}" title="{e(heading_of(row))}">{label}</a>'
    if number is None:
        up = "All stages of this line"
        href = f"/line/{int(line)}"
    else:
        page = (int(number) - 1) // PAGE + 1
        up = f"Stage {int(number)} of {int(count)}"
        href = f"/line/{int(line)}" + (f"?page={page}" if page > 1 else "")
    return ('<div class="stagenav" role="navigation" aria-label="Stages of this line">'
            + side(prev, "prev", "&lsaquo; Back") + f'<a class="up" href="{e(href)}">{e(up)}</a>'
            + side(nxt, "next", "Next &rsaquo;") + "</div>")


def line_label(kind, side, tag):
    if not kind:
        return "no stage line"
    return f"{kind}, {side} ({tag}; our label)"


ZONE_NOTE = "our reading of the stage row's ChapterID (ASSUMED: no client script reads it)"


def zone_groups(app):
    """{id text: {"name", "status", "season"}} from the `zone_groups` meta key; None when the cache has no such key."""
    row = app.db.execute("SELECT value FROM meta WHERE key='zone_groups'").fetchone()
    return None if row is None else json.loads(row[0])


def chapter_label(chapter, zones, season=None):
    """(HTML, same-season state) of a stage's `chapter` field; see the label table in docs/web/README.md (WEB-7)."""
    if chapter is None:
        return "no chapter id", None
    if zones is None:
        return e(f"chapter {int(chapter)}"), None
    z = zones.get(str(int(chapter)))
    if z is None:
        return e(f"chapter id {int(chapter)} (not a zone group id)"), None
    if z.get("name"):
        text = f'zone group <b>{e(z["name"])}</b> (id {int(chapter)})'
    else:
        text = e(f"zone group {int(chapter)} (name not translated in the language table)")
    state = "unknown"
    zs = z.get("season")
    if season is not None and zs is not None:
        state = "same" if int(zs) == int(season) else "other"
        if state == "other":
            text += e(f"; a zone group of season {int(zs)}, this stage is season {int(season)}")
    return f'<span data-zone="{int(chapter)}" data-zs="{state}">{text}</span>', state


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


def index_page(app):
    lines = {}
    status = app.site.statuses()
    for stage, season, line, kind, side, tag in app.db.execute(
            "SELECT stage, season, line, kind, side, side_tag FROM stages ORDER BY season, line, stage"):
        d = lines.setdefault((season, line), {"label": line_label(kind, side, tag), "n": 0, "c": dict.fromkeys(FILTERS.values(), 0)})
        d["n"] += 1
        d["c"][status.get(stage, "none")] += 1
    rows, season = [], None
    for (s, line), d in sorted(lines.items()):
        if s != season:
            rows.append(f'<tr><th colspan="{3 + len(FILTERS)}">Season {int(s)}</th></tr>')
            season = s
        cells = "".join(f'<td class="n">{d["c"][v]}</td>' for v in FILTERS.values())
        rows.append(f'<tr><td><a href="/line/{int(line)}">line {int(line)}</a></td><td>{e(d["label"])}</td>'
                    f'<td class="n">{d["n"]}</td>{cells}</tr>')
    head = "".join(f'<th class="n">{e(STATUS_LABEL[v])}</th>' for v in FILTERS.values())
    body = (f'<table><tr><th>Line</th><th>Label</th><th class="n">Stages</th>{head}</tr>{"".join(rows)}</table>')
    return layout("Stage lines", body, app.banners)


def line_page(app, line, query):
    rows = app.db.execute("SELECT stage, season, number, kind, side, side_tag, chapter FROM stages WHERE line=? "
                          "ORDER BY number, stage", (line,)).fetchall()
    if not rows:
        return None
    status = app.site.statuses()
    flt = query.get("filter", [""])[0]
    want = FILTERS.get(flt)
    shown = [r for r in rows if want is None or status.get(r[0], "none") == want]
    try:
        page = max(1, int(query.get("page", ["1"])[0]))
    except ValueError:
        page = 1
    pages = max(1, math.ceil(len(shown) / PAGE))
    page = min(page, pages)
    cells = "".join(
        f'<a class="cell s-{STATUS_CLASS[status.get(r[0], "none")]}" href="/stage/{int(r[0])}" '
        f'title="{e(STATUS_LABEL[status.get(r[0], "none")])}">{"?" if r[2] is None else int(r[2])}</a>'
        for r in shown[(page - 1) * PAGE: page * PAGE])
    counts = {v: sum(status.get(r[0], "none") == v for r in rows) for v in FILTERS.values()}
    nav = " ".join(f'<a href="/line/{int(line)}?filter={k}">{e(STATUS_LABEL[v])} ({counts[v]})</a>'
                   for k, v in FILTERS.items())
    pager = " ".join(f'<a href="/line/{int(line)}?{"filter=" + e(flt) + "&amp;" if want else ""}page={p}">{p}</a>'
                     for p in range(1, pages + 1)) if pages > 1 else ""
    zones = zone_groups(app)
    labels = sorted({(r[6], r[1]) for r in rows}, key=lambda c: (c[0] is None, c[0] or 0, c[1]))
    chapters = "; ".join(chapter_label(c, zones, season)[0] for c, season in labels)
    note = f'<p class="muted">{e(ZONE_NOTE)}</p>' if zones is not None and "data-zone=" in chapters else ""
    from gamelab.web import push as push_plan  # OPT-68; it imports this module; "" without `app.push_root` or a valid plan file
    body = (f'<p>Season {int(rows[0][1])}; {e(line_label(*rows[0][3:6]))}; {chapters}.</p>{note}'
            f'{push_plan.line_html(app, line)}'
            f'<p><a href="/line/{int(line)}">all ({len(rows)})</a> {nav}</p>'
            f'<p class="muted">showing {len(shown)} stages, page {page} of {pages}</p>'
            f'<div class="grid">{cells}</div><p>{pager}</p>')
    return layout(f"Line {int(line)}", body, app.banners)


# ---- board
def _xy(col, row, size):
    return size * math.sqrt(3) * (col + 0.5 * (row & 1)), size * 1.5 * row


def tile_name(names, tid):
    """The name a board tile and its hover text show: the English name when the status is en, else `an unnamed unit`
    (never a codename, an id or the Han text; those are in the closed About panel)."""
    return plain_name(names, tid)


def _tile(app, names, tid, cell=None, heroes=(), **extra):
    """A unit dict for `board.field_svg` / `board.team_html`: name, portrait and faction URLs (None without the art map or
    the file), `title` the full unit label, a link to the hero page for a hero the cache has."""
    root, amap = getattr(app, "art_root", None), getattr(app, "art", None)
    from gamelab.web import extra_units  # the cache gives both twins the pair's name: a tile says which one it is (WEB-13)
    name = extra_units.TWINS[tid]["name"] if tid in extra_units.TWINS else tile_name(names, tid)
    unit = {"tid": tid, "name": name, "title": name,
            "face": art.url(amap, root, "unit", tid) if amap else None,
            "fac": art.url(amap, root, "faction", tid) if amap else None}
    if cell is not None:
        unit["cell"] = tuple(cell)
    if tid in heroes:
        unit["href"] = f"/hero/{int(tid)}"
    unit.update(extra)
    return unit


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


def _subline(line_text, data, best, info):
    """The line under a card: what the drawn team won, or the stage's status when there is no team."""
    if not best:
        return f'{e(line_text)}{"; " if line_text else ""}{e(STATUS_LABEL[data["status"]])}'
    now = best["now"]
    return (f'{e(line_text)}{"; won" if line_text else "Won"} {int(best["saved_wins"])} of {int(best["seeds"])} test battles'
            + (f', latest check {int(now["wins"])} of {int(best["seeds"])}' if now else "")
            + f', {e(board.short(best["damage"]))} damage in total'
            + (f', levels as of {e(levels.ms_text(info["login_ms"]))}'
               if info and info.get("source") in ("battle", "login", "captures") and levels.ms_text(info.get("login_ms")) != "unknown"
               else ""))


def stage_card(app, stage, number, line_text, lineup, data, best, nm, rule=None, info=None, extras=None, pill=True,
               opening='<section class="stagecard">', tag=""):
    """The `<section class="stagecard">` of the stage page (WEB-9 step 5): the stage pill, a subline, the hex board with
    the enemy lineup and, where its squares are saved, the best team, then the artifact tab and the team row. The enemy
    stands on its stored cell, the team on its slot's cell from the `squares` meta key (a pet too: MEASURED 1 run, 50 of
    50 pet units of 25 winning battles stand on their slot's cell at the first tick). A tile shows the name only.
    The pets are the ones the picture draws (`stage_cards.board_units`, WEB-14); where they are not known the card says so."""
    squares = {str(k): tuple(v) for k, v in app.squares.items()} if app.squares else None
    amap, root = getattr(app, "art", None), getattr(app, "art_root", None)
    heroes = {r[0] for r in app.db.execute("SELECT id FROM heroes")}
    foes = [_tile(app, nm, u["tid"], u["cell"], heroes) for u in (lineup["units"] if lineup else [])]
    team, cards, artifact, notes, pet_note = [], [], None, [], None
    if best:
        from gamelab.web import stage_cards  # it imports this module
        m, w = best["match"], best["winner"]
        units, pet_note = stage_cards.board_units(app, best, m)
        names = names_of(app.db, "unit", [u[1] for u in units])
        missing = 0
        info = info or team_levels(app, best, rule)
        own = (info or {}).get("heroes", {})
        for kind_, tid, slot in units:
            lvl, frame = own.get(tid, (None, None)) if kind_ == "hero" else (None, None)
            extra = {"level": lvl, "frame": frame}
            cards.append(_tile(app, names, tid, None, heroes, pet=kind_ != "hero", **extra))
            if slot is not None and squares and str(slot) in squares:
                team.append(_tile(app, names, tid, squares[str(slot)], heroes, pet=kind_ == "pet", **extra))
            else:
                missing += 1
        if missing and app.squares is None and not getattr(app, "squares_key", True):
            notes.append("This cache has no squares row, so the team is not drawn on the board: run `.venv/bin/python -m "
                         "tools.web build --part stages` to save it.")
        elif missing:
            notes.append(f"Squares not saved for {missing} of {len(units)} units of this team: they are not drawn on the board.")
        artifact = artifact_of(app, best)
        artifact["icon"] = art.url(amap, root, "fairy", artifact["id"]) if amap and artifact["state"] == "known" else None
        artifact["name"] = {"known": artifact["name"], "none": "No artifact", "unknown": "Artifact not recorded"}[artifact["state"]]
    sub = _subline(line_text, data, best, info)
    if amap is None:
        notes.append("This cache has no portrait map: run `.venv/bin/python -m tools.web build --part stages` to draw portraits.")
    shown = "?" if number is None else int(number)
    extra = ([f'<p class="muted" data-levels="{e(info["source"])}">{e(info["text"])}</p>'] if best and info and info["text"] else []) \
        + [f'<p class="muted">{e(n)}</p>' for n in notes]
    if extras is not None:  # the page puts these technical lines in its closed About panel
        extras.extend(extra)
        extra = []
    return (opening + tag + '<link rel="stylesheet" href="/static/board.css">'
            + (f'<div class="pill">Stage {shown}</div>' if pill else "") + f'<p class="sub">{sub}</p>'
            + board.field_svg(foes, squares, team) + (board.team_html(cards, artifact) if best else "")
            + (f'<p class="muted" data-pet="unknown">{e(pet_note)}</p>' if pet_note else "")
            + "".join(extra) + "</section>")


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
    """The "Saved teams" table: every candidate with hero chips (portraits, lazy), wins, now, damage and a link to
    its page view (`?team=<token>`, no file name); the drawn one is marked. "" when the stage has no candidate."""
    cands = data["candidates"]
    if not cands:
        return ""
    ids = [t for c in cands for t in c["winner"]["order"]]
    names = names_of(app.db, "unit", ids)
    amap, root = getattr(app, "art", None), getattr(app, "art_root", None)
    urls = {t: art.url(amap, root, "unit", t) if amap else None for t in set(ids)}  # once a hero, not once a team
    rows = []
    for c in cands:
        w = c["winner"]
        chips = []
        for t in w["order"]:
            url = urls[t]
            title = e(plain_name(names, t))
            if url:
                chips.append(f'<img class="chip" data-tid="{int(t)}" src="{e(url)}" alt="{e(tile_name(names, t))}" title="{title}" loading="lazy">')
            else:
                chips.append(f'<span class="chip" data-tid="{int(t)}" title="{title}">{e(tile_name(names, t) or "unit " + str(int(t)))}</span>')
        now = f'{int(c["now"]["wins"])} of {int(c["seeds"])}' if c["now"] else "-"
        mine = drawn is not None and c["file"] == drawn["file"] and w["rank"] == drawn["winner"]["rank"]
        token = team_token(c["file"], w["rank"])
        last = "shown above" if mine else f'<a href="/stage/{int(stage)}?team={token}">show</a>'
        rows.append(f'<tr{" class=drawn" if mine else ""} data-team="{token}"><td>{"".join(chips)}</td>'
                    f'<td class="n" data-label="Won">{int(c["saved_wins"])} of {int(c["seeds"])}</td>'
                    f'<td class="n" data-label="Latest check">{now}</td>'
                    f'<td class="n" data-label="Damage" title="{e(board.full(c["damage"]))}">{e(board.short(c["damage"]))}</td>'
                    f'<td>{last}</td></tr>')
    return ('<table class="teams"><tr><th>Team</th><th class="n">Won</th><th class="n">Latest check</th>'
            '<th class="n">Damage</th><th></th></tr>' + "".join(rows) + "</table>")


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


def stat_rows(attrs, attribs):
    """([<tr> HTML], hidden): the enemy's stats a player can name, one row per name. A stat shows only when the cache has an
    English client name for its key; keys that share a name (the PvP, PvE and `IgnUnctrl` variants) show the shortest key
    once, so no two labels are equal; every other key is counted in `hidden` and never printed."""
    from gamelab.web import hero_pages
    best = {}
    for k in sorted(attribs):
        tips = ((attrs.get(k) or {}).get("tips")) or {}
        label = tips.get("en") if tips.get("status") in hero_pages.SHOWN else None
        if label and (label not in best or (len(k), k) < (len(best[label]), best[label])):
            best[label] = k
    rows = [f'<tr><td>{e(label)}</td><td class="n">{e(_fmt(attribs[k]))}</td></tr>'
            for label, k in sorted(best.items(), key=lambda kv: kv[1])]
    return rows, len(attribs) - len(rows)


def panel(id, title, body, count=None, open_=True, hint=None):
    """A folding block of the stage page (WEB-13): `<details class="panel">` with the title and an optional count."""
    n = ("" if count is None else f'<span class="count">{int(count)}</span>') + (f'<span class="hint">{e(hint)}</span>' if hint else "")
    return (f'<details class="panel" id="{id}"{" open" if open_ else ""} data-key="{id}"><summary><h2>{e(title)}</h2>{n}</summary>'
            f'<div class="pbody">{body}</div></details>')


UNDATED = "saved before searches were dated"


def _day(at):
    """The `<time>` of a search's date, as the header's dates; None when there is none."""
    d = None if at is None else _when(at)
    return None if d is None else _time_tag(d)


def _searched(data, at):
    """`searched DATE` for a card's tag, `UNDATED` without a date. When the best team's search and the other one fall on the
    same date shown, the time too, so that the two tags differ. UTC, as the date."""
    d = None if at is None else _when(at)
    return UNDATED if d is None else f"searched {_time_tag(d)}{_clock(data, d)}"


def _clock(data, d):
    """`, HH:MM UTC` when both cards' searches are dated and fall on `d`'s day, else ""."""
    other = data["other"]
    both = (data["searched"].get(data["best"]["file"]), other["at"]) if other else (None, None)
    days = [None if at is None else _when(at) for at in both]
    same = all(days) and days[0].date() == days[1].date()
    return f", {d:%H:%M} UTC" if same else ""


def _best_tag(stage, data, best):
    """The `cardtag` line of the top card (WEB-13): a team that is not the best says so; the best says when it was searched
    if another search's team is shown under it; else nothing. A named view of the best team saved by another file (the
    same order, squares, artifact and level) has no tag."""
    if best is not data["best"]:
        if _key(best["winner"]) == _key(data["best"]["winner"]):
            return ""
        return (f'<p class="cardtag"><b>A saved team</b>, not the best one. <a href="/stage/{int(stage)}">show the best '
                'team</a></p>')
    if not data["other"]:
        return ""
    word = "Updated" if data["other"]["relation"] == "earlier" else "Best"
    return f'<p class="cardtag"><b>{word}</b>: {_searched(data, data["searched"].get(best["file"]))}</p>'


def _other_tag(stage, data, token):
    """The `cardtag` line of the second card: another search's team, earlier or later than the best one's."""
    other = data["other"]
    if other["relation"] == "earlier":
        said = f'<b>Earlier formation</b>: {_searched(data, other["at"])}.'
    else:
        d = None if other["at"] is None else _when(other["at"])
        when = "" if d is None else f" ({_time_tag(d)}{_clock(data, d)})"
        said = f'<b>Later search</b>{when}: not better than the team above.'
    return f'<p class="cardtag">{said} <a href="/stage/{int(stage)}?team={token}">details</a></p>'


def _picture_card(app, stage, data, best, info, pic, board_link, opening=None, tag="", lazy=False):
    """The `<section class="stagecard pic">` of a team whose picture is drawn: the tag, the subline, the picture, a link per
    hero and the link to the board view. `opening` and `lazy` are the second card's."""
    order = best["winner"]["order"]
    names = names_of(app.db, "unit", order)
    heroes = {r[0] for r in app.db.execute("SELECT id FROM heroes")}
    who = "".join(f'<a href="/hero/{int(t)}">{e(plain_name(names, t))}</a>' if t in heroes
                  else f'<span>{e(plain_name(names, t))}</span>' for t in order)
    alt = "Formation: " + ", ".join(plain_name(names, t) for t in order)
    note = ('<p class="muted">This result saved no squares: the team is shown on the formation the search started from.</p>'
            if pic["info"]["squares"] == "template" else "")
    opening = opening or f'<section class="stagecard pic" data-team="{team_token(best["file"], best["winner"]["rank"])}">'
    load = ' loading="lazy"' if lazy else ""
    return ('<link rel="stylesheet" href="/static/board.css">'
            f'{opening}{tag}<p class="sub">{_subline("", data, best, info)}</p>'
            f'<a class="formation" href="{e(pic["url"])}"><img class="formation"{load} src="{e(pic["url"])}" width="1080" '
            f'alt="{e(alt)}"></a>'
            f'<p class="who">{who}<a class="alt" href="{board_link}">Board view</a></p>{note}</section>')


def stage_page(app, stage, query=None):
    row = app.db.execute("SELECT stage, season, line, number, kind, side, side_tag, grp, rule, chapter FROM stages "
                         "WHERE stage=?", (stage,)).fetchone()
    if row is None:
        return None
    _, season, line, number, kind, side, tag, grp, rule, chapter = row
    query = query or {}
    view = (query.get("view") or [None])[0]  # absent: the picture view
    if view not in (None, "board"):
        return None
    got = app.db.execute("SELECT json FROM enemies WHERE stage=?", (stage,)).fetchone()
    lineup = json.loads(got[0]) if got else None
    data = app.site.stage(stage)
    best, ok = pick_team(app, data, query)  # the drawn team: the best one unless `?file=&rank=` names another
    if not ok:
        return None
    units = lineup["units"] if lineup else []
    nm = names_of(app.db, "unit", [u["tid"] for u in units])
    all_seasons = seasons(app)
    srow = (all_seasons or {}).get(str(int(season)))
    heading = stage_heading(kind, number, stage, srow.get("main") if srow else None)

    def heading_of(r):
        sr = all_seasons.get(str(int(season))) if all_seasons else None
        return stage_heading(kind, r[1], r[0], sr.get("main") if sr else None)
    header = (f'<header class="stagehead" data-stage="{int(stage)}"><link rel="stylesheet" href="/static/stage.css">'
              f'{season_line(season, all_seasons)}<h1>{e(heading)}</h1>'
              f'{stage_nav(app, stage, season, line, number, heading_of)}</header>')
    zone_html, zstate = chapter_label(chapter, zone_groups(app), season)
    zone_note = f'<p class="muted">{e(ZONE_NOTE)}</p>' if zstate is not None else ""
    head = (f'<p>{e(line_label(kind, side, tag))}; stage {"?" if number is None else int(number)} of '
            f'<a href="/line/{int(line)}">line {int(line)}</a>; stage ID {int(stage)}; season {int(season)}; '
            f'{zone_html}; battle group {int(grp)}, attribute rule {int(rule)}.</p>{zone_note}')
    # enemies: player words in the open panel, ids and cells in the closed one
    from gamelab.web import hero_pages  # it imports this module
    attrs = hero_pages.load_attrs(app.db)
    if lineup is None:
        foes_html = '<p class="muted">no enemy lineup in the cache for this stage: run the build again.</p>'
        foes_tech = ""
    else:
        rows = []
        for i, u in enumerate(sorted(units, key=lambda u: (u["cell"][0], u["cell"][1], u["tid"]))):
            atk = (u.get("attribs") or {}).get("ATK")
            srows, hidden = stat_rows(attrs, u.get("attribs") or {})
            more = f'<p class="muted">{hidden} more internal values are not shown</p>' if hidden else ""
            rows.append(f'<tr><td>{e(plain_name(nm, u["tid"]))}</td>'
                        f'<td class="n" data-label="Level">{e(_fmt(u["level"]))}</td>'
                        f'<td class="n" data-label="Health" title="{e(board.full(u["hp"]))}">{e(board.short(u["hp"]))}</td>'
                        f'<td class="n" data-label="Attack" title="{e(board.full(atk))}">{e(board.short(atk))}</td>'
                        f'<td><details data-key="foe-{i}"><summary>All stats</summary><table>{"".join(srows)}</table>{more}</details></td></tr>')
        foes_html = ('<table class="foes"><tr><th>Name</th><th class="n">Level</th><th class="n">Health</th>'
                     '<th class="n">Attack</th><th>Stats</th></tr>' + "".join(rows) + "</table>")
        foes_tech = ("<p>Enemy ids and cells: " + "; ".join(
            f'{e(unit_label(nm, u["tid"]))} at {e(str(u["cell"][0]))}, {e(str(u["cell"][1]))}'
            for u in sorted(units, key=lambda u: (u["cell"][0], u["cell"][1], u["tid"]))) + ".</p>")
    # saved results: how often a search was run, in words; the files are in About
    ent = "".join(f'<tr><td class="n">{x["seeds"]}</td><td class="n">{x["winners"]}</td>'
                  + (f'<td>{day}</td></tr>' if (day := _day(data["searched"].get(x["file"]))) else
                     f'<td title="{UNDATED}">-</td></tr>') for x in data["entries"])
    saved = ('<table><tr><th class="n">Test battles per team</th><th class="n">Winning teams found</th><th>Searched</th></tr>'
             + ent + "</table>"
             ) if ent else '<p class="muted">not searched: no saved result for this stage.</p>'
    files = ("<table><tr><th>File</th><th class=\"n\">Seeds</th><th class=\"n\">Winning teams</th><th>Phase 1</th></tr>" + "".join(
        f'<tr><td>{e(x["file"])}</td><td class="n">{x["seeds"]}</td><td class="n">{x["winners"]}</td>'
        f'<td>{"unusable stage document" if x["bad_doc"] else e(_phase1(x["phase1"]))}</td></tr>' for x in data["entries"])
        + "</table>") if data["entries"] else ""
    # the drawn team
    team_html, tech, info = "", "", team_levels(app, best, rule)
    pic = None

    # one budget for the page's pictures: the page lock is held while waiting and one thread draws
    left = 0 if view == "board" else PICTURE_WAIT  # the board view shows none
    # WEB-15: a picture for every saved team would pass the host's file limit, so a hosted copy draws the two of the plain page
    pictured = {team_token(c["file"], c["winner"]["rank"]) for c in (data["best"], (data["other"] or {}).get("cand")) if c}

    def picture_of(cand, cand_info):
        nonlocal left
        from gamelab.web import stage_cards  # it imports this module
        token = team_token(cand["file"], cand["winner"]["rank"])
        if hosted(app) and token not in pictured:
            return {"state": "none", "url": None, "why": "the hosted copy draws only the best team and the other search's", "info": None}
        own = (cand_info or {}).get("heroes", {})  # the picture shows the levels the board shows, and none where it shows none
        started = time.monotonic()
        got = stage_cards.shown(app, stage, cand, cand["match"], heading,
                                {t: own.get(t, (None, None))[0] for k, t, _ in cand["match"]["units"] if k == "hero"},
                                f"{stage}|{token}", left)
        left = 0 if got["state"] == "drawing" else max(0, left - (time.monotonic() - started))
        return got
    if best:
        pic = picture_of(best, info)
        team_names = names_of(app.db, "unit", [u[1] for u in best["match"]["units"] if u[0] == "hero"])
        w = best["winner"]
        af = artifact_of(app, best)
        art_text = af["name"] + (f' +{af["level"]}' if af["level"] else "")
        drawn = (pic["info"] or {}).get("artifact")
        if af["state"] == "unknown" and drawn and drawn["id"] is not None:  # the picture draws the template's: say so
            row_ = names_of(app.db, "artifact", [drawn["id"]]).get(drawn["id"])
            named = row_[0] if row_ and row_[1] == "en" and row_[0] else "an artifact (name not known yet)"
            art_text = (named + (f' +{drawn["level"]}' if drawn["level"] else "")
                        + " (from the formation the search started from; the result does not record it)")
        m = best["match"]
        seeds = best["entry"]["inputs"].get("seed_list") or []
        order = ", ".join(e(unit_label(team_names, t)) for t in w["order"])
        eng = m.get("run_engine")
        now = best["now"]
        per = ""
        if m["rows"]:
            per = ('<table><tr><th class="n">Test battle</th><th>Result</th><th class="n">Damage</th>'
                   '<th class="n">Seconds</th></tr>' + "".join(
                       f'<tr><td class="n">{i}</td><td>{"won" if r["result"] == 1 else "not won"}</td>'
                       f'<td class="n" title="{e(board.full(r["damage"]))}">{e(board.short(r["damage"]))}</td>'
                       f'<td class="n">{e(_fmt(r["battle_secs"]))}</td></tr>'
                       for i, r in enumerate(sorted(m["rows"], key=lambda r: str(r["seed"])), 1)) + "</table>")
            if len(m["rows"]) > 6:
                per = f'<details data-key="battles"><summary>{len(m["rows"])} test battles</summary>{per}</details>'
        plain_team = ", ".join(e(plain_name(team_names, t)) for t in w["order"])
        team_html = (
            '<div class="facts">'
            f'<p>Team: {plain_team}</p><p>Artifact: {e(art_text)}</p>'
            f'<p>Won {int(best["saved_wins"])} of {int(best["seeds"])} test battles</p>'
            + (f'<p>Latest check: won {int(now["wins"])} of {int(best["seeds"])} test battles</p>' if now
               else "<p>Latest check: not done yet</p>") + "</div>" + per)
        tech = ('<div class="facts">'
                f'<p>Team (placed order): {order}.</p>'
                f'<p>Saved: {int(best["saved_wins"])} of {int(best["seeds"])} seeds won'
                f'{", engine " + e(eng) if eng else ", saved before the history store (engine unknown)"}; file '
                f'{e(best["file"])}.</p><p>Seed list: {e(", ".join(str(s) for s in seeds))}.</p>'
                f'<p>Now (current engine {e(app.site.engine)}): '
                + (f'{int(now["wins"])} of {int(best["seeds"])} seeds won ({e(now["source"])})' if now
                   else "not checked on this engine") + ".</p>"
                + (f'<p>Match to stored battles: {e(m["verdict"])}.</p>' if m["verdict"] == "matched"
                   else f'<p>Not replayable: {e(m["reason"] or "")}.</p>') + "</div>")
        if m["replay"] and hosted(app):
            team_html += f'<p class="muted">{REPLAY_NOTE}</p>'
        elif m["replay"]:
            team_html += (f'<p><button id="replay" type="button" data-stage="{int(stage)}" '
                          f'data-team="{team_token(best["file"], w["rank"])}">Run this team again</button></p>'
                          '<div id="replay-out" class="muted"></div>')
    if data["replay_off"]:
        tech += f'<p class="muted">Replay is off: {e(data["replay_off"])}</p>'
    card_notes = []
    keyed = any(k in query for k in ("team", "file", "rank"))
    named = f"team={team_token(best['file'], best['winner']['rank'])}" if best and keyed else ""  # the links keep a named team
    drawing_note = ('<p class="muted" data-drawing="1">Drawing the picture of this formation; it replaces the board '
                    'in a moment.</p>')
    top_tag = _best_tag(stage, data, best) if best else ""
    if pic and pic["state"] == "ready" and view is None:
        card_html = _picture_card(app, stage, data, best, info, pic,
                                  f"/stage/{int(stage)}?view=board" + (f"&amp;{named}" if named else ""), tag=top_tag)
    else:
        card_html = stage_card(app, stage, number, "", lineup, data, best, nm, rule, info, card_notes, pill=False,
                               tag=top_tag)
        if pic and (pic["state"] == "ready" or pic["state"] == "drawing" and view == "board"):
            card_html += (f'<p class="who"><a class="alt" href="/stage/{int(stage)}{"?" + named if named else ""}">'
                          'Picture view</a></p>')
        elif pic and pic["state"] == "drawing" and view is None:
            card_html += drawing_note
    other_note = ""
    if data["other"] and view is None and not keyed:  # WEB-13: the other search's team under the best, as its own view draws it
        cand = data["other"]["cand"]
        cand = dict(cand, match=app.site.match(cand["entry"], cand["winner"]), card_order=list(cand["winner"]["order"]))
        token = team_token(cand["file"], cand["winner"]["rank"])
        cand_info = team_levels(app, cand, rule)
        other_pic = picture_of(cand, cand_info)
        opening = f'<section class="stagecard pic other" data-rel="{data["other"]["relation"]}" data-team="{token}">'
        tag = _other_tag(stage, data, token)
        if other_pic["state"] == "ready":
            card_html += _picture_card(app, stage, data, cand, cand_info, other_pic,
                                       f"/stage/{int(stage)}?view=board&amp;team={token}", opening, tag, lazy=True)
        else:  # its board; the lines that explain it are its own view's
            card_html += stage_card(app, stage, number, "", lineup, data, cand, nm, rule, cand_info, [], pill=False,
                                    opening=opening, tag=tag)
            if other_pic["state"] == "drawing":
                card_html += drawing_note
            else:
                other_note = f'<p class="muted">No picture of the other formation: {e(other_pic["why"].rstrip("."))}.</p>'
    if pic:
        card_notes.append(f'<p class="muted">No picture: {e(pic["why"].rstrip("."))}.</p>' if pic["state"] == "none" else
                          f'<p class="muted">Picture: squares from {e(SQUARES_FROM[pic["info"]["squares"]])}; camp pet '
                          f'{e(PETS_FROM[pic["info"]["pets"]])}; hero records '
                          f'from {e(pic["info"]["records"])}.</p>')
    card_notes.append(other_note)
    teams = saved_teams(app, stage, data, best)
    from gamelab.web import ladder as copied_teams; copied = copied_teams.panel_html(app, stage, lineup, nm)  # OPT-66; it imports this module; "" without `app.ladder_root` or a valid stage file
    from gamelab.web import push as push_plan; plan_html = push_plan.stage_html(app, stage, lineup, nm)  # OPT-68; the same, by `app.push_root` and the plan file
    sr = (all_seasons or {}).get(str(int(season)))
    if all_seasons is None:
        about_season = (f'<p class="muted">Season {int(season)}. This cache has no season names: run `.venv/bin/python -m '
                        'tools.web build --part stages`.</p>')
    elif sr is None:
        about_season = f'<p>Season {int(season)} has no row in this cache.</p>'
    else:
        t = lambda v: utc_text(v) if v else "none"
        about_season = (f'<p>Season ID {int(season)}: name {e(sr.get("name") or "not kept")}, title {e(sr.get("title") or "not kept")}; '
                        f'OpenTs {t(sr.get("open"))}, CloseTs {t(sr.get("close"))}, ClientCloseTs {t(sr.get("client_close"))}.</p>')
    about = (head + about_season + "<p>The heading's line title is our label.</p>" + foes_tech + tech + files
             + "".join(card_notes))
    cands = len(data["candidates"])
    refresh = 2 if 'data-drawing="1"' in card_html else 30  # WEB-13: live.js swaps #live; a quick look while drawing
    live = "" if hosted(app) else f' data-refresh="{refresh}"'
    body = (f'<div id="live"{live}><div class="cards">{card_html}</div>'
            '<div class="details">'
            + (panel("team", "Best team" if best is data["best"] else "Saved team", team_html) if best else "")
            + (panel("teams", "Saved teams", teams, cands, cands <= 6) if teams else "")
            + plan_html
            + copied
            + panel("enemies", "Enemies", foes_html, len(units) if lineup is not None else None)
            + panel("results", "Saved results", saved, len(data["entries"]), len(data["entries"]) <= 6)
            + panel("about", "About this stage", about, open_=False, hint="ids, files and technical notes")
            + "</div></div>"
            + "".join(f'<script src="/static/{f}.js" defer></script>' for f in (("stage",) if hosted(app) else ("stage", "live", "site"))))
    return layout(heading, body, app.banners, head=header)


def _phase1(p):
    if not isinstance(p, dict):
        return "-"
    return f"{p.get('battles', '?')} battles, {p.get('wins', '?')} wins, {p.get('host_errors', '?')} host errors"
