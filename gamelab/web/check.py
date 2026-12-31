"""`tools.web check`: render every page in process and print the five lines of the plan's Outcome table (WEB-1 step 9).

Lines (counts only, no names): stage pages that render with the engine's lineup; pages that hold a CJK character (by page
and by source field of the cache); best team shown on the stages that have a saved winner; best winners matched to stored
battles; the replay sample. With the pack's heroes (WEB-2) three more lines follow: the hero pages that render with their
stats, the stored grid rows against heroes' qualities times the grid points, and the attribute names, then the skills
line (rows with English text, fallback heroes, unknown tags, link keys; `gamelab.web.skills.summarize`), the synergy line and the lore
line (`lore_lines`; every lore page in both genders). Exit 0 only when every pack stage renders with a lineup and no other page fails, no page
holds a CJK character, the best team is shown on every stage that has one, and every sampled job is done and every
compared battle equals the new outcome of the merged recheck reports of the current engine. A sample passes only when
every job replayed at least one battle of the current pack (not only `other pack`, `hash differs`, ...) and at least one
battle was compared: a sample no report covers prints `compared 0` and fails. A stage that is in the pack and not in the cache is a failed page; a
page that raises is a failed page, counted with its stage. The check judges the saved results and reports as listed at its
start (`Site.held`); a file saved later is seen by the next check.
"""
import contextlib
import json
import re
import sqlite3
import time
from collections import Counter
from pathlib import Path
import hashlib

from gamelab.web import account, account_pages, art, hero_pages, home, levels, pages, search, stage_cards, store, synergy_pages, ui
from tools import card_rules, redraw_cards
from tools.formation_card import display_level

CJK = re.compile("[⺀-鿿豈-﫿぀-ヿ가-퟿ｦ-ﾟ]+")
REPLAYED = ("same", "differ", "result")  # the kinds of a battle that was played on this pack
BOARD_VIEW = {"view": ["board"]}  # WEB-13: the older lines read the board; the picture has its own line
DIGEST = re.compile(r"/stage-card/([0-9a-f]{16})\.webp")
LIVE = re.compile(r'<main id="live" data-refresh="(?:30|2)">')
LIVE_JS = '<script src="/static/live.js" defer'


def _field(app, run):
    """Which column of the cache holds the text of a CJK run found in a page."""
    for col in ("name", "codename"):
        if app.db.execute(f"SELECT 1 FROM names WHERE {col}=? LIMIT 1", (run,)).fetchone():
            return f"names.{col}"
    for table in ("heroes", "attrs", "hero_skills", "glossary"):  # the cache stores these as JSON (CJK as \\u escapes): search the decoded strings
        for (doc,) in app.db.execute(f"SELECT json FROM {table}"):
            if run in "\n".join(_strings(json.loads(doc))):
                return table
    for kind, doc in app.db.execute("SELECT kind, json FROM lore_docs"):  # the lore part's rows, attributed to their kind
        if run in "\n".join(_strings(json.loads(doc))):
            return f"lore_docs.{kind}"
    for (doc,) in app.db.execute("SELECT json FROM lore_plots"):
        if run in "\n".join(_strings(json.loads(doc))):
            return "lore_plots"
    return "page text"


def _strings(v):
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from _strings(x)
    elif isinstance(v, list):
        for x in v:
            yield from _strings(x)


TEAM_ROW = re.compile(r'<div class="team" data-heroes="([0-9]+)">')
BUILD_HEROES = "run `.venv/bin/python -m tools.web build --part heroes`"
BUILD_SKILLS = "run `.venv/bin/python -m tools.web build --part skills`"
BUILD_STAGES = "run `.venv/bin/python -m tools.web build --part stages`"
BUILD_LORE = "run `.venv/bin/python -m tools.web build --part lore`"
BUILD_SYNERGY = "run `.venv/bin/python -m tools.web build --part synergy`"


def render_all(app, pack_stages, out=print, pack_heroes=None):
    """(stats, failures): stats is a dict of counts; failures a list of (stage or page name, reason). `pack_heroes`
    ([{"id", "max_quality"}], WEB-2) adds `/heroes`, `/stats` and one page per hero: `st["hero_failures"]` lists the
    hero pages that fail, `st["hero_ok"]` those that render with a stats table."""
    db, site = app.db, app.site
    cached = {r[0] for r in db.execute("SELECT stage FROM stages")}
    lineups = {r[0] for r in db.execute("SELECT stage FROM enemies")}
    statuses = site.statuses()
    expected = sorted(s for s, v in statuses.items() if v in ("every seed", "some seeds"))
    st = {"stages": len(pack_stages), "ok": 0, "pages": 0, "cjk_pages": 0, "expected": len(expected), "shown": 0,
          "fields": Counter(), "heroes": None, "hero_ok": 0, "hero_failures": [], "syn_failures": [], "section": {},
          "syn_pools": {}, "guide": [], "lore_failures": [], "lore_blocks": {}, "lore_hero_blocks": {}, "story": {},
          "zone": {"pages": 0, "ids": set(), "same": 0, "bad": [], "wrong": []},
          "unlisted": None, "board": board_state(app, expected), "head": {},
          "cards": {}, "live": 0}  # WEB-13: {stage with a winner: (default view, board view)}; pages with the live area
    failures = []
    zones = pages.zone_groups(app)
    chapter_of = dict(db.execute("SELECT stage, chapter FROM stages")) if zones is not None else {}

    def scan(html):
        runs = CJK.findall(html)
        if runs:
            st["cjk_pages"] += 1
            for f in {_field(app, r) for r in runs}:
                st["fields"][f] += 1

    for s in sorted(pack_stages):
        st["pages"] += 1
        try:
            page = pages.stage_doc(app, s, BOARD_VIEW) if s in cached else None
            html = page and ui.render(page)
        except Exception as e:
            failures.append((s, type(e).__name__))
            continue
        if page is None:
            failures.append((s, "not in the cache"))
            continue
        default = None
        if s in st["board"]["winners"]:  # the default view holds the picture; its own lines are formation_lines'
            try:
                default = pages.stage_doc(app, s)
                html += ui.render(default)
            except Exception:  # noqa: BLE001 - counted by formation_lines
                pass
            st["cards"][s] = (default, page)
        views = 1 + (default is not None)
        st["live"] += len(LIVE.findall(html)) == html.count(LIVE_JS) == views
        scan(html)  # one page of the english line, whichever view holds the character
        st["head"][s] = page["props"]
        if zones is not None:
            zone = page["props"]["about"]["zone"]
            if zone:
                st["zone"]["pages"] += 1
                st["zone"]["ids"].add(zone["id"])
                st["zone"]["same"] += zone["state"] == "same"
                if str(zone["id"]) != str(chapter_of.get(s)):
                    st["zone"]["wrong"].append(s)
            elif str(chapter_of.get(s)) in zones:
                st["zone"]["bad"].append(s)
        if s not in lineups:
            failures.append((s, "no enemy lineup"))
            continue
        board_page(app, st["board"], s, page["props"])
        st["ok"] += 1
    shown = set()
    for s in expected:
        try:
            page = pages.stage_doc(app, s, BOARD_VIEW)
        except Exception:
            continue
        if page and any(t["drawn"] for t in page["props"]["teams"]) and page["props"]["cards"]:
            shown.add(s)
    st["shown"] = len(shown)
    other = [("lines", lambda: ui.render(home.lines_doc(app)))]
    for (line,) in db.execute("SELECT DISTINCT line FROM stages ORDER BY line").fetchall():
        other.append((f"line {line}", lambda line=line: ui.render(pages.line_doc(app, line, {}))))
    for name, make in other:
        st["pages"] += 1
        try:
            page = make()
        except Exception as e:
            failures.append((name, type(e).__name__))
            continue
        if page is None:
            failures.append((name, "no page"))
        else:
            scan(page)
    if pack_heroes is not None:
        st["heroes"] = len(pack_heroes)
        for name, make in (("heroes", lambda: ui.render(hero_pages.heroes_doc(app, {}))),
                           ("stats", lambda: ui.render(hero_pages.stats_doc(app, {}))),
                           ("glossary", lambda: ui.render(hero_pages.glossary_doc(app)))):
            st["pages"] += 1
            try:
                scan(make())
            except Exception as e:
                st["hero_failures"].append((name, type(e).__name__))
        for h in pack_heroes:
            st["pages"] += 1
            try:
                doc = hero_pages.hero_doc(app, h["id"], {})
                page = doc and ui.render(doc)
            except Exception as e:
                st["hero_failures"].append((h["id"], type(e).__name__))
                continue
            if page is None:
                st["hero_failures"].append((h["id"], "not in the cache"))
                continue
            scan(page)
            st["section"][h["id"]] = doc["props"]["pairs"]["state"]
            if not doc["props"]["stats"]:
                st["hero_failures"].append((h["id"], "no stats table"))
            else:
                st["hero_ok"] += 1
            st["pages"] += 1  # the season-off variant: its texts differ, so a CJK character may be only there
            try:
                other = hero_pages.hero_doc(app, h["id"], {"text": ["mn"]})
                other = other and ui.render(other)
            except Exception as e:
                st["hero_failures"].append((h["id"], f"text=mn: {type(e).__name__}"))
                continue
            if other is None:
                st["hero_failures"].append((h["id"], "text=mn: no page"))
            else:
                scan(other)
        _render_synergy(app, st, scan)
    _render_lore(app, st, scan, pack_heroes or [])
    _render_unlisted(app, st, scan)
    return st, failures


def _render_synergy(app, st, scan):
    """Render `/synergy` for every pool and every line it offers, and `/guide`; scan them for CJK."""
    pools, _ = synergy_pages.load(app)
    st["syn_pools"] = pools
    todo = [("synergy", {})] if not pools else []
    for pid, t in sorted(pools.items()):
        todo.append((f"synergy {pid}", {"pool": [pid]}))
        for ln, d in sorted((t.get("lines") or {}).items()):
            if d["informative"] >= synergy_pages.MIN_LINE:
                todo.append((f"synergy {pid} line {ln}", {"pool": [pid], "line": [ln]}))
    for name, q in todo + [("guide", {})]:
        st["pages"] += 1
        try:
            doc = (synergy_pages.guide_doc if name == "guide" else synergy_pages.synergy_doc)(app, q)
            page = ui.render(doc)
        except Exception as e:
            st["syn_failures"].append((name, type(e).__name__))
            continue
        scan(page)
        if name == "guide":
            st["guide"] = [s["id"] for s in doc["props"].get("sections", ())]


def _render_lore(app, st, scan, pack_heroes):
    """Draw every lore page in both genders (`?g=m`, `?g=f`) and the Stories section of every hero page that has
    stories; scan them for CJK. `st["lore_blocks"]` counts the archive pages, items and cases in the documents of the male
    pages, `st["lore_hero_blocks"]` the story blocks of each hero page (both genders must agree)."""
    from gamelab.web import lore_pages
    if not lore_pages.built(app):
        return
    todo = [("lore", lambda q: lore_pages.lore_doc(app, q)), ("archive", lambda q: lore_pages.archive_doc(app, q)),
            ("cases", lambda q: lore_pages.cases_doc(app, q))]
    for gid, _, _, _ in lore_pages.docs(app, "group"):
        todo.append((f"archive group {gid}", lambda q, gid=gid: lore_pages.group_doc(app, gid, q)))
    blocks = Counter()
    _render_story(app, st, scan)
    for name, make in todo:
        for g in ("m", "f"):
            st["pages"] += 1
            try:
                doc = make({"g": [g]})
                if doc is not None:
                    scan(ui.render(doc))
            except Exception as ex:
                st["lore_failures"].append((name, type(ex).__name__))
                continue
            if doc is None:
                st["lore_failures"].append((name, "no page"))
            elif g == "m":
                blocks["case"] += len(doc["props"].get("cases", ()))
                blocks["apage"] += sum(len(t["pages"]) for t in doc["props"].get("texts", ()) if isinstance(t, dict))
                blocks["aitem"] += len(doc["props"].get("items", ()))
    st["lore_blocks"] = dict(blocks)
    storied = {int(i) for i, _, _, d in lore_pages.docs(app, "hero") if d}
    for h in pack_heroes:
        if h["id"] not in storied:
            continue
        counts = []
        for g in ("m", "f"):
            st["pages"] += 1
            try:
                doc = hero_pages.hero_doc(app, h["id"], {"g": [g]})
                page = doc and ui.render(doc)
            except Exception as ex:
                st["lore_failures"].append((f"hero {h['id']}", type(ex).__name__))
                break
            if page is None:
                st["lore_failures"].append((f"hero {h['id']}", "not in the cache"))
                break
            scan(page)
            counts.append(len(doc["props"]["stories"]["stories"]))
        else:
            st["lore_hero_blocks"][h["id"]] = counts[0] if counts[0] == counts[1] else -1


def _said(rows):
    """{dialogue row id: the page says that it is not translated} of the rows of a conversation, answers included."""
    from gamelab.web import lore_pages
    out = {}
    for r in rows:
        out[r["row"]] = r["text"] == [{"kind": "muted", "nodes": [lore_pages.UNTRANSLATED]}]
        for o in r.get("options", ()):
            out.update(_said(o["rows"]))
    return out


def _render_story(app, st, scan):
    """Draw the story pages in both genders: `/lore/story`, every chapter, every story line and every talk page (the
    plots no step lists, 50 a page). `st["story"]` keeps the counts that were drawn, `seen`: the plot ids in the documents of
    the line pages and talk pages, and `rows`: {dialogue row id: (stored status, note shown)} of those male documents. A line
    page leaves out a plot that holds nothing; it counts when the plot's own page says so. An exception anywhere is a `failed`
    entry, never a crash."""
    from gamelab.web import lore_pages
    out = st["story"] = {"chapters": 0, "lines": 0, "seen": set(), "rows": {}, "failed": []}
    stored = {}
    for pid, doc in app.db.execute("SELECT plot, json FROM lore_plots"):
        stored.update({pid * 100 + r["n"]: r["text"].get("status", "") for r in json.loads(doc)["lines"]})
    listed = {}  # {plot: the texts its story steps hold for it}
    try:
        todo = [("story", None, lambda q: lore_pages.story_doc(app, q))]
        for cid, _, _, _ in lore_pages.docs(app, "chapter"):
            todo.append((f"chapter {cid}", "chapters", lambda q, cid=cid: lore_pages.chapter_doc(app, int(cid), q)))
        for lid, _, _, d in lore_pages.docs(app, "line"):
            todo.append((f"line {lid}", "lines", lambda q, lid=lid: lore_pages.line_doc(app, int(lid), q)))
            for p in (p for s in d["steps"] for p in s["plots"]):
                listed.setdefault(p["id"], []).extend((p["des"], p["outline"]))
        for (ch, kind), ids in sorted(lore_pages.talk_groups(app).items()):
            for n in range(1, -(-len(ids) // lore_pages.PER_PAGE) + 1):
                todo.append((f"talk {ch}/{kind} page {n}", "talk",
                             lambda q, ch=ch, kind=kind, n=n: lore_pages.talk_doc(app, ch, kind, {**q, "page": [str(n)]})))
    except Exception as ex:
        out["failed"].append(("story pages", type(ex).__name__))
        return
    for name, counter, make in todo:
        good = 0
        for g in ("m", "f"):
            st["pages"] += 1
            try:
                doc = make({"g": [g]})
                if doc is None:
                    out["failed"].append((name, "no page"))
                    continue
                scan(ui.render(doc))
                good += 1
                if g == "m" and counter in ("lines", "talk"):
                    talks = doc["props"].get("conversations") or [c for s in doc["props"].get("steps", ()) for c in s["conversations"]]
                    out["seen"].update(c["id"] for c in talks)
                    out["rows"].update({rid: (stored.get(rid, ""), note) for c in talks for rid, note in _said(c["rows"]).items()})
            except Exception as ex:
                out["failed"].append((name, type(ex).__name__))
        if good == 2 and counter in ("chapters", "lines"):
            out[counter] += 1
    for pid, texts in listed.items():
        if pid not in out["seen"] and not any(map(lore_pages.present, texts)):
            doc = lore_pages.plot_doc(app, pid, {})
            if doc and not doc["props"]["conversations"][0]["rows"] and "skip" not in doc["props"]["conversations"][0]:
                out["seen"].add(pid)


def regions_lines(app, st):
    """The `regions` line of the WEB-7 Outcome and whether it passes: the stage pages that name a zone group, counted from
    the rendered pages (`data-zone`), the distinct ids and how many have a name, and the pages where the zone group's
    season is the stage's (`data-zs="same"`). A cache without the `zone_groups` key fails. A stage whose stored chapter is
    a key of the dict but whose page has no `data-zone` fails; a chapter that is no zone group is counted, not failed."""
    zones = pages.zone_groups(app)
    if zones is None:
        return [f"regions: not built: {BUILD_STAGES}"], False
    z = st["zone"]
    named = sum(1 for i in z["ids"] if zones.get(str(i), {}).get("name"))
    line = (f"regions: {z['pages']} of {st['stages']} stage pages name a zone group ({len(z['ids'])} ids, {named} named); "
            f"the zone group's season is the stage's on {z['same']} of {st['stages']}")
    lines = [line] + [f"  failed: stage {s}: its chapter is a zone group id but the page does not say so" for s in z["bad"][:20]]
    lines += [f"  failed: stage {s}: the page names a zone group other than the stage's stored chapter" for s in z["wrong"][:20]]
    if not zones:
        lines.append(f"  failed: the zone_groups key holds no zone group: {BUILD_STAGES}")
    elif not named:
        lines.append("  failed: none of the stored zone groups has a name shown")
    return lines, not z["bad"] and not z["wrong"] and bool(zones) and bool(named)


HEAD_BASE = {"regular AFK": ("AFK", True), "regular Phantimal": ("Phantimal", True), "Season Apex": ("Apex", True),
             "Phantimal Apex": ("Phantimal Apex", False)}  # written again on purpose: the page's own table is not trusted
MONTHS_ISO = "%Y-%m-%dT%H:%M:%SZ"
MONTH_NAMES = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")  # again on purpose


def _printed(ts):
    """`D Mon YYYY` (UTC) as the page prints a date, or None when the time cannot be formatted."""
    try:
        t = time.gmtime(int(ts))
    except (OverflowError, OSError, ValueError, TypeError):
        return None
    return f"{t.tm_mday} {MONTH_NAMES[t.tm_mon - 1]} {t.tm_year}"


def _iso(ts):
    try:
        return time.strftime(MONTHS_ISO, time.gmtime(int(ts)))
    except (OverflowError, OSError, ValueError, TypeError):
        return None


def head_lines(app, st):
    """The `stage head` line of the WEB-13 Outcome and whether it passes. The head of each stage's document is
    compared with sources the page did not compute: the heading from the stage row's kind and number and the
    season's `main` flag, the season's id, the stored season title and name, the dates
    from the stored open and close times, and the Previous and Next links from the stage ids of the stage's season and line.
    A cache without the `seasons` key fails, and so does a key that holds no kept name or title."""
    row = app.db.execute("SELECT value FROM meta WHERE key='seasons'").fetchone()
    if row is None:
        return [f"stage head: not built: {BUILD_STAGES}"], False
    seasons = json.loads(row[0])
    stages = {r[0]: r[1:] for r in app.db.execute("SELECT stage, season, line, number, kind FROM stages")}
    line_of = {}
    for sid, (season, line, _, _) in sorted(stages.items()):
        line_of.setdefault((season, line), []).append(sid)
    good = named = dated = ends = 0
    bad = []
    for s, got in sorted(st["head"].items()):
        season, line, number, kind = stages[s]
        row = seasons.get(str(season))
        ids = line_of[(season, line)]
        i = ids.index(s)
        prev, nxt = (ids[i - 1] if i else None), (ids[i + 1] if i + 1 < len(ids) else None)
        why = None
        if got["stage"] != s:
            why = "no header"
        elif row is None:
            why = "the stored seasons hold no row for its season"
        else:
            base, prefix = HEAD_BASE.get(kind, (kind, False)) if kind else (None, False)
            heading = (f'{"Season " if prefix and row.get("main") is False else ""}{base} Stage {int(number)}'
                       if kind and number is not None else f"Stage {s}")
            o, c = row.get("open") or 0, row.get("close") or 0
            want = [o, c] if o > 0 and c > o else [o] if o > 0 else []
            want = [] if None in [_iso(t) for t in want] else want
            shown, up = [got["season"][k] for k in ("opens", "closes") if got["season"][k]], got["nav"]["up"]
            times = [x["iso"] for x in shown]
            title, name = row.get("title") or "", row.get("name") or ""
            page_no = (int(number) - 1) // 200 + 1 if number is not None else None
            sides = [f"/stage/{x}" if x is not None else None for x in (prev, nxt)]
            if got["season"]["id"] != season:
                why = "the season line is another season's"
            elif got["heading"] != heading:
                why = "the heading is not the stage's"
            elif (got["season"]["name"] or "") != (f"{title}, {name}" if title and name and title != name else title or name) \
                    or [x["text"] for x in shown] != [_printed(t) for t in want]:
                why = "the season line is not the stored title, name and dates as printed"
            elif times != [_iso(t) for t in want]:
                why = "the season dates are not the stored ones"
            elif (up["number"], up["of"], up["href"]) != (number, len(ids), f"/line/{line}" + (f"?page={page_no}" if page_no else "")):
                why = "the line link's text or address is not the stage's position in its line"
            elif [x and x["href"] for x in (got["nav"]["prev"], got["nav"]["next"])] != sides:
                why = "Previous or Next is not the neighbour in its line"
        if why:
            bad.append((s, why))
            continue
        good += 1
        named += bool(row.get("title") or row.get("name"))
        dated += bool(times)
        ends += prev is None or nxt is None
    line = (f"stage head: {good} of {st['stages']} stage pages show their season, line title and number and link the previous "
            f"and next stage of their line; season named on {named}, dated on {dated}; first or last of a line {ends}")
    lines = [line] + [f"  failed: stage {s}: {why}" for s, why in bad[:20]]
    if not any(r.get("title") or r.get("name") for r in seasons.values()):
        lines.append(f"  failed: the seasons key holds no season name: {BUILD_STAGES}")
    return lines, not bad and good == st["stages"] and len(lines) == 1


def _render_unlisted(app, st, scan):
    """Draw `/lore/unlisted` (every page number) and every `/lore/unlisted/<plot>` in both genders (WEB-7). Without the
    summary row `st["unlisted"]` stays None. Otherwise it keeps `rows` ({row id: (status, note shown)}) and `plots` of the
    documents of the male list pages, `pages` drawn, `marked` (pages whose heading begins with the title, that hold the expected
    plots and, on a list, name each with the note) and `failed`."""
    from gamelab.web import lore_pages
    if lore_pages.unlisted_summary(app) is None:
        return
    out = st["unlisted"] = {"rows": {}, "plots": set(), "pages": 0, "marked": 0, "failed": []}
    ids = lore_pages.unlisted_ids(app)
    last = max(1, -(-len(ids) // lore_pages.PER_PAGE))
    stored = {int(pid): {int(pid) * 100 + x["n"]: x["text"].get("status", "") for x in json.loads(doc)["lines"]}
              for pid, doc in app.db.execute("SELECT id, json FROM lore_docs WHERE kind='unlisted'")}
    per = lore_pages.PER_PAGE
    todo = [(f"unlisted page {n}", True, [int(i) for i in ids[(n - 1) * per: n * per]],
             lambda q, n=n: lore_pages.unlisted_doc(app, {**q, "page": [str(n)]})) for n in range(1, last + 1)]
    todo += [(f"unlisted plot {pid}", False, [int(pid)], lambda q, pid=pid: lore_pages.unlisted_plot_doc(app, int(pid), q))
             for pid in ids]
    for name, listing, expected, make in todo:
        for g in ("m", "f"):
            st["pages"] += 1
            try:
                doc = make({"g": [g]})
                if doc is None:
                    out["failed"].append((name, "no page"))
                    continue
                scan(ui.render(doc))
            except Exception as ex:
                out["failed"].append((name, type(ex).__name__))
                continue
            out["pages"] += 1
            talks = doc["props"]["conversations"]
            if (doc["props"]["heading"].startswith(lore_pages.UNLISTED_TITLE) and [c["id"] for c in talks] == expected
                    and all(c.get("name", "").endswith(lore_pages.UNLISTED_NOTE) for c in talks if listing)):
                out["marked"] += 1
            on_page = {rid: note for c in talks for rid, note in _said(c["rows"]).items()}
            want = {rid: status for x in expected for rid, status in stored.get(x, {}).items()}
            if on_page.keys() != want.keys():
                out["failed"].append((f"{name} (g={g})", "its rows are not the stored rows of its plots"))
            if g == "m" and listing:
                out["plots"].update(c["id"] for c in talks)
                out["rows"].update({rid: (want.get(rid, ""), note) for rid, note in on_page.items()})


def unlisted_lines(app, st):
    """The `unlisted` line of the WEB-7 Outcome and whether it passes, counted from the rendered pages: a stored row counts
    when its `data-row` is on a list page, a stored plot when its heading is. English is a rendered row whose status is en
    or split with no not-translated note; plain a plain one; the rest is not translated. A cache without the summary row
    fails; so does a stored row that is on no page, a page that failed, and a page that lacks the marking."""
    u = st["unlisted"]
    if u is None:
        return [f"unlisted: not built: {BUILD_LORE}"], False
    stored_rows, stored_plots = set(), set()
    for pid, doc in app.db.execute("SELECT id, json FROM lore_docs WHERE kind='unlisted'"):
        stored_plots.add(int(pid))
        stored_rows.update(int(pid) * 100 + x["n"] for x in json.loads(doc)["lines"])
    rendered = {r: v for r, v in u["rows"].items() if r in stored_rows}
    english = sum(1 for s, n in rendered.values() if s in ("en", "split") and not n)
    plain = sum(1 for s, n in rendered.values() if s == "plain")
    seen = len(stored_plots & u["plots"])
    line = (f"unlisted: {len(rendered)} of {len(stored_rows)} rows outside the index on a page ({seen} of {len(stored_plots)} "
            f"conversations); English {english}, plain {plain}, not translated {len(rendered) - english - plain}; marked on "
            f"{u['marked']} of {u['pages']} pages")
    lines = [line] + [f"  failed: {s}: {why}" for s, why in u["failed"][:20]]
    if len(rendered) != len(stored_rows):
        lines.append(f"  {len(stored_rows) - len(rendered)} of {len(stored_rows)} stored rows are on no page")
    ok = (len(rendered) == len(stored_rows) and seen == len(stored_plots) and not u["failed"] and u["marked"] == u["pages"])
    return lines, ok


def story_lines(app, st):
    """The `story` line and its detail lines, and whether they pass. Every figure is counted
    from the rendered pages: a stored plot counts when its heading is on a line page or a talk page (the plots no step
    lists are on talk pages, so that is every stored plot). Dialogue is counted from the `data-row` rows the pages render,
    the way `lore --count` counts it: not empty, not plain, English when the status is `en` or `split` and the page does
    not show the not-translated note. A stored dialogue row that is on no page fails the line."""
    from gamelab.web import lore_pages
    if not lore_pages.built(app):
        return [], True
    sd = st["story"]
    n_ch = len(lore_pages.docs(app, "chapter"))
    n_ln = len(lore_pages.docs(app, "line"))
    stored = {r[0] for r in app.db.execute("SELECT plot FROM lore_plots")}
    seen = len(stored & sd["seen"])
    stored_rows = {p * 100 + x["n"] for p, doc in ((r[0], json.loads(r[1])) for r in app.db.execute("SELECT plot, json FROM lore_plots"))
                   for x in doc["lines"]}
    rendered = sd["rows"]
    counted = [(s, note) for s, note in rendered.values() if s not in ("empty", "plain")]
    english = sum(1 for s, note in counted if s in ("en", "split") and not note)
    missing = len(stored_rows - set(rendered))
    line = (f"story: {sd['chapters']} of {n_ch} chapters and {sd['lines']} of {n_ln} story lines render; {seen} of "
            f"{len(stored)} plots on a page; dialogue {english} of {len(counted)} lines in English")
    lines = [line] + [f"  failed: {s}: {why}" for s, why in sd["failed"][:20]]
    if missing:
        lines.append(f"  {missing} of {len(stored_rows)} stored dialogue rows are on no page")
    ok = (sd["chapters"] == n_ch and sd["lines"] == n_ln and seen == len(stored) and not sd["failed"] and not missing)
    return lines, ok


BUILD_SEARCH = "run `.venv/bin/python -m tools.web build --part search`"
SAMPLE_PER_KIND = 25
FIXED_QUERIES = ("the", "and", "you", "with", "will", "not", "a", "zzqxwvk")  # common words, a one-letter prefix, an invented word
SLOWEST_MS = 200
FAILED_SHOWN = 20


def _spaced(rows, n):
    """Up to `n` of `rows`, evenly spaced from the first to the last."""
    if len(rows) <= n:
        return rows
    return [rows[i * (len(rows) - 1) // (n - 1)] for i in range(n)]


def _on_page(line, text):
    """True when `text` (a page's plain text) holds `line`. A dialogue line is `Speaker: text` in the index, and the page
    writes the speaker in bold before the text with no colon, so that form is accepted too."""
    line = search.clean(line)
    return line in text or (": " in line and line.replace(": ", " ", 1) in text)


def _sample(app, out_failed):
    """(opened, total) of up to 25 stored documents of each kind, evenly spaced by rowid: `server.route` answers 200 for the
    document's URL and the page's plain text (`search.from_html`) holds every line of the document's body, and a `#anchor` of
    the URL is an `id` on the page. A document with no body (a hero whose texts are hidden) has no line to find and is not
    sampled."""
    from urllib.parse import parse_qs, urlsplit
    from gamelab.web import server
    opened = total = 0
    for kind in search.KINDS:
        rows = app.db.execute("SELECT url, body FROM search WHERE kind=? AND body != '' ORDER BY rowid", (kind,)).fetchall()
        for url, body in _spaced(rows, SAMPLE_PER_KIND):
            total += 1
            u = urlsplit(url)
            try:
                status, _, page = server.route(app, u.path, parse_qs(u.query))
            except Exception as e:
                out_failed.append(f"{url}: {type(e).__name__}")
                continue
            html = page.decode("utf-8")
            text = search.from_html(html)
            lines = body.split("\n")
            missing = next((i for i, line in enumerate(lines, 1) if not _on_page(line, text)), None)
            if status != 200:
                out_failed.append(f"{url}: status {status}")
            elif missing is not None:
                out_failed.append(f"{url}: the page does not hold body line {missing} of {len(lines)}")
            elif u.fragment and f'id="{u.fragment}"' not in html:
                out_failed.append(f"{url}: no anchor {u.fragment}")
            else:
                opened += 1
    return opened, total


def _slowest_ms(app):
    """The slowest of the 8 fixed queries in milliseconds, each as the whole `/search` page (the query, the top five of each
    kind and the stale check: what a reader waits for), the best of 3 runs so one busy moment does not fail the check."""
    from gamelab.web import search_pages
    worst = 0.0
    for q in FIXED_QUERIES:
        best = None
        for _ in range(3):
            t = time.perf_counter()
            ui.render(search_pages.search_doc(app, {"q": [q]}))
            best = min(best, time.perf_counter() - t) if best is not None else time.perf_counter() - t
        worst = max(worst, best * 1000)
    return worst


def _dialogue_rows(app):
    """(indexed, shown): the dialogue rows of the stored plots that the pages show, and how many of them have their line in
    the body of their plot's document (their female line too, in the `?g=f` document, when it differs). A row repeated in a
    plot is one line, found once."""
    bodies = {}
    for url, body in app.db.execute("SELECT url, body FROM search WHERE kind='dialogue'"):
        bodies[url] = set(body.split("\n"))
    shown = indexed = 0
    for pid, j in app.db.execute("SELECT plot, json FROM lore_plots"):
        have, have_f = bodies.get(f"/lore/plot/{pid}", set()), bodies.get(f"/lore/plot/{pid}?g=f", set())
        for r in json.loads(j)["lines"]:
            text = search._lore(app, r["text"])
            if text is None:
                continue
            sp = search._lore(app, r["speaker"]) if r.get("speaker") else None
            m, f = (f"{sp[0]}: {text[0]}", f"{sp[1]}: {text[1]}") if sp else (text[0], text[1])
            shown += 1
            indexed += m in have and (f == m or f in have_f)
    return indexed, shown


def _any_shown(*texts):
    from gamelab.web import lore_pages
    return any(lore_pages.is_shown(t) for t in texts)


def expected_kinds(app):
    """The kinds whose source tables hold a text the pages show, read from the tables themselves (not through the indexer's
    document rules), so an indexer that makes no document of a kind cannot pass: `{kind}`."""
    from gamelab.web import lore_pages, synergy_pages
    db, out = app.db, set()
    heroes = {r[0] for r in db.execute("SELECT id FROM heroes")}
    if heroes:
        out.add("hero")
    for hid, j in db.execute("SELECT hero, json FROM hero_skills"):
        d = json.loads(j)
        rows = d["skills"] + [r for rs in d["season"].values() for r in rs]
        if hid in heroes and any(search.shown(r.get(k)) for r in rows for k in ("name", "ep", "mn", "text")):
            out.add("skill")
    if any(v.get("kind") not in ("picture", "none") and search.shown(v) for v in hero_pages.load_glossary(app)[0].values()):
        out.add("glossary")
    if any(r.get("has_row") and search.shown(r.get("tips")) for r in hero_pages.load_attrs(db).values()):
        out.add("stat")
    if synergy_pages.load(app)[0]:
        out.add("guide")
    if db.execute("SELECT 1 FROM stages LIMIT 1").fetchone():
        out.add("stage")
    if not lore_pages.built(app):
        return out
    if any(_any_shown(c.get("name"), c.get("text"), c.get("tip")) for _, _, _, c in lore_pages.docs(app, "chapter")):
        out.add("chapter")
    if any(_any_shown(d["name"], *[s.get(k) for s in d["steps"] for k in ("story", "detail")],
                      *[p.get(k) for s in d["steps"] for p in s["plots"] for k in ("des", "outline")])
           for _, _, _, d in lore_pages.docs(app, "line")):
        out.add("line")
    if any(int(hid) in heroes and _any_shown(*[s.get("story") for s in stories]) for hid, _, _, stories in lore_pages.docs(app, "hero")):
        out.add("story")
    if (any(_any_shown(g.get("zone_name")) for _, _, _, g in lore_pages.docs(app, "group"))
            or any(_any_shown(p.get("title"), p.get("content")) for _, _, _, t in lore_pages.docs(app, "text") for p in t["pages"])
            or any(i["has_row"] and _any_shown(i.get("content")) for _, _, _, i in lore_pages.docs(app, "item"))
            or any(_any_shown(c.get("name"), c.get("text")) for _, _, _, c in lore_pages.docs(app, "case"))):
        out.add("archive")
    if any(_any_shown(*[r["text"] for r in json.loads(j)["lines"]]) for (j,) in db.execute("SELECT json FROM lore_plots")):
        out.add("dialogue")
    if lore_pages.unlisted_summary(app) is not None and any(
            _any_shown(*[r["text"] for r in json.loads(j)["lines"]]) for (j,) in db.execute("SELECT json FROM lore_docs WHERE kind='unlisted'")):
        out.add("unlisted")
    return out


def _index_differences(app):
    """(missing, extra, lines): the documents `search.docs` makes from the cache now that the stored index lacks, the stored ones
    it does not make, and up to 3 `failed:` lines naming a kind and URL (never a text). The comparison is of whole
    `(kind, url, title, body)` rows, so a document that moved, changed or went missing is found."""
    stored = Counter(app.db.execute("SELECT kind, url, title, body FROM search"))
    made = Counter(search.docs(app))
    missing, extra = made - stored, stored - made
    lines = [f"  failed: index: {sum(missing.values())} documents made from the cache are not in the index, "
             f"{sum(extra.values())} stored ones are not made from it now"]
    for label, diff in (("missing", missing), ("extra", extra)):
        lines += [f"  failed: index {label}: {k} {u}" for k, u, _, _ in sorted(diff)[:3]]
    return sum(missing.values()), sum(extra.values()), lines


def search_lines(app, st):
    """The `search` line of the WEB-5 Outcome table and its detail lines, and whether they pass: an index that is built and
    made by this code from the cache as it is now (`search.stale_why`), the stored documents equal to the ones `search.docs`
    makes from the cache (whole rows), a document of every kind whose source tables hold shown text (`expected_kinds`), every
    shown dialogue row indexed, every sampled document opening a page that holds every line of its body, the slowest fixed
    query under 200 ms, and no document with a CJK character. A cache that is not
    built, or older than a version 7 file, has no search table."""
    from gamelab.names import CJK as NAMES_CJK
    from gamelab.web import lore_pages
    db = app.db
    if not search.built(db):
        return [f"search: not built: {BUILD_SEARCH}"], False
    why = search.stale_why(db)
    if why == "version":
        return [f"search: the index was made by another version of the indexer (stored {store.get_meta(db).get('search_version')}, "
                f"now {search.SEARCH_VERSION}): {BUILD_SEARCH}"], False
    if why:
        return [f"search: the index is older than the cache: {BUILD_SEARCH}"], False
    counts = dict(db.execute("SELECT kind, COUNT(*) FROM search GROUP BY kind"))
    docs = sum(counts.values())
    kinds = ", ".join(f"{k} {counts.get(k, 0)}" for k in search.KINDS)
    indexed, shown = _dialogue_rows(app) if lore_pages.built(app) else (0, 0)
    failed = []
    opened, total = _sample(app, failed)
    ms = _slowest_ms(app)
    cjk = sum(1 for t, b in db.execute("SELECT title, body FROM search") if NAMES_CJK.search(t) or NAMES_CJK.search(b))
    lines = [f"search: {docs} docs ({kinds}); dialogue rows indexed {indexed} of {shown} shown; sample {opened} of {total} "
             f"results open a page that holds their text; slowest of {len(FIXED_QUERIES)} fixed queries {round(ms)} ms; "
             f"docs holding CJK {cjk}"]
    lines += [f"  failed: sample: {f}" for f in failed[:FAILED_SHOWN]]
    missing, extra, diff_lines = _index_differences(app)
    if missing or extra:
        lines += diff_lines
    empty = sorted(expected_kinds(app) - {k for k, n in counts.items() if n})
    lines += [f"  failed: kind {k}: the cache holds shown text for it and the index has no document of it" for k in empty]
    ok = (bool(docs) and indexed == shown and opened == total and ms < SLOWEST_MS and cjk == 0
          and not missing and not extra and not empty)
    return lines, ok


def _lore_texts(app):
    """Every stored {"en", "status"} text of the kinds the lore pages show, found by shape."""
    def walk(v):
        if isinstance(v, dict):
            if "en" in v and "status" in v:
                yield v
            else:
                for x in v.values():
                    yield from walk(x)
        elif isinstance(v, list):
            for x in v:
                yield from walk(x)
    for kind, doc in app.db.execute("SELECT kind, json FROM lore_docs WHERE kind IN ('hero','group','text','item','case','chapter','line','unlisted')"):
        yield from walk(json.loads(doc))
    for (doc,) in app.db.execute("SELECT json FROM lore_plots"):  # the dialogue, the skip text and the choice options
        yield from walk(json.loads(doc))


def lore_lines(app, st, pack_heroes):
    """The lore line and its detail lines, and whether they pass. Every figure is counted from
    the stored rows and the rendered pages. A cache with no lore rows prints `lore: not built` and fails."""
    import re
    from gamelab.web import lore_pages, richtext
    if not lore_pages.built(app):
        return [f"lore: not built: {BUILD_LORE}"], False
    shown = lore_pages.is_shown
    heroes = [(int(i), d) for i, _, _, d in lore_pages.docs(app, "hero") if d]
    stories = [s for _, d in heroes for s in d]
    on_pages = sum(1 for i, d in heroes if st["lore_hero_blocks"].get(i) == len(d))
    texts = [t for _, _, _, t in lore_pages.docs(app, "text")]
    pages = [p for t in texts for p in t["pages"]]
    items = [d for _, _, _, d in lore_pages.docs(app, "item")]
    cases = [d for _, _, _, d in lore_pages.docs(app, "case")]
    entries, labels = lore_pages.links(app)
    unknown = unknown_link = 0
    keys = set()
    for t in _lore_texts(app):
        if not shown(t):
            continue
        for g in ("m", "f"):
            txt = lore_pages.picked(t, g)
            _, s = richtext.to_nodes(txt, labels)
            unknown += sum(s["unknown"].values())
            unknown_link += s["unknown_link"]
        keys.update(re.findall(r"<link=([A-Za-z0-9_]+)>", t["en"] + t.get("f", "")))
    resolve = sum(1 for k in keys if k in entries and entries[k]["kind"] in ("tip", "picture"))
    blocks = st["lore_blocks"]
    line = (f"lore: hero stories {sum(1 for s in stories if shown(s['story']))} of {len(stories)} on {on_pages} of "
            f"{len(heroes)} hero pages; archive {sum(1 for p in pages if shown(p['content']))} of {len(pages)} pages of "
            f"{len(texts)} texts; item stories {sum(1 for i in items if shown(i['content']))} of {len(items)}; "
            f"cases {sum(1 for c in cases if shown(c['text']))} of {len(cases)}; markup: {unknown} unknown tags; "
            f"links: {resolve} of {len(keys)} keys resolve")
    lines = [line]
    problems = []
    if blocks.get("apage") != len(pages):
        problems.append(f"{blocks.get('apage')} archive page blocks rendered for {len(pages)} stored pages")
    if blocks.get("aitem") != len(items):
        problems.append(f"{blocks.get('aitem')} item blocks rendered for {len(items)} stored items")
    if blocks.get("case") != len(cases):
        problems.append(f"{blocks.get('case')} case rows rendered for {len(cases)} stored cases")
    lines += [f"  {t}" for t in problems]
    lines += [f"  failed: {s}: {why}" for s, why in st["lore_failures"][:20]]
    lines += [f"  failed: hero {i}: stories on the page differ from the cache" for i, d in heroes
              if st["lore_hero_blocks"].get(i) != len(d)][:20]
    if unknown_link:
        lines.append(f"  {unknown_link} links with a key that is not in the glossary")
    ok = (on_pages == len(heroes) and not problems and not st["lore_failures"] and not unknown and not unknown_link
          and resolve == len(keys))
    return lines, ok


def synergy_lines(app, st, pack_heroes):
    """The synergy line and its detail lines, and whether they pass. No `synergy` rows: the line
    says so and names the build, and fails only when a history store exists."""
    import itertools
    from pathlib import Path
    pools = st["syn_pools"]
    if not pools:
        folder = getattr(app.site, "history_dir", None)
        exists = bool(folder) and (Path(folder) / "battles.db").is_file()
        return [f"synergy: not built: {BUILD_SYNERGY}"], not exists
    t = pools[synergy_pages.default_pool(pools)]
    n = len(t["heroes_ids"])
    npairs = n * (n - 1) // 2
    pairs_i = sum(1 for c in t["pairs"] if c["lo"] is not None)
    heroes_i = sum(1 for c in t["heroes"] if c["lo"] is not None)
    searched = {h for p in pools.values() for h in p["heroes_ids"]} & {h["id"] for h in pack_heroes}
    with_section = sum(1 for h in searched if st["section"].get(h) == "in")
    _, small, _ = synergy_pages._load_all(app)
    small &= {h["id"] for h in pack_heroes}
    say_not = sum(1 for h in pack_heroes if h["id"] not in searched and h["id"] not in small
                  and st["section"].get(h["id"]) == "not")
    say_small = sum(1 for h in pack_heroes if h["id"] in small and st["section"].get(h["id"]) == "small")
    from gamelab.web.build import SYNERGY_VERSION
    no_squares = synergy_pages._squares(app) is None  # an older build: section 7 only tells the reader to build
    guide = sum(1 for i in range(1, len(synergy_pages.SECTIONS) + 1)
                if f"s{i}" in st["guide"] and not (no_squares and i == len(synergy_pages.SECTIONS)))
    built = dict(app.db.execute("SELECT key, value FROM meta WHERE key='synergy_version'")).get("synergy_version")
    old = built is not None and built != str(SYNERGY_VERSION)
    line = (f"synergy: {pairs_i} of {npairs} pairs and {heroes_i} of {n} heroes of the main pool shown with an interval; "
            f"partners on {with_section} of {len(searched)} searched hero pages, {say_not} say not searched, {say_small} only in pools too small to measure; "
            f"guide sections {guide} of {len(synergy_pages.SECTIONS)}")
    lines = [line]
    if synergy_pages.store_changed(app):
        lines.append(f"  {synergy_pages.CHANGED}")
    if no_squares or old:
        lines.append(f"  the synergy rows were built by an older version (stored {built}, now {SYNERGY_VERSION}"
                     f"{', no squares row' if no_squares else ''}): {BUILD_SYNERGY}")
    lines += [f"  failed: {s}: {why}" for s, why in st["syn_failures"][:20]]
    ok = (not old and pairs_i == npairs and heroes_i == n and with_section == len(searched)
          and say_not == len(pack_heroes) - len(searched) - len(small) and say_small == len(small) and guide == len(synergy_pages.SECTIONS)
          and not st["syn_failures"])
    return lines, ok


def hero_lines(app, st, pack_heroes):
    """The three hero lines, and whether they pass: pages, stored grid rows, attribute names."""
    from gamelab.web import heroes
    ids = [h["id"] for h in pack_heroes]
    expected = sum(h["max_quality"] for h in pack_heroes) * heroes.POINTS
    got = 0
    for hero, q, doc in app.db.execute("SELECT hero, quality, json FROM hero_stats"):
        if hero in set(ids):
            got += len(json.loads(doc)["rows"])
    attrs = [json.loads(r[0]) for r in app.db.execute("SELECT json FROM attrs")]
    no_row = sum(1 for a in attrs if not a["has_row"])
    named = sum(1 for a in attrs if a["has_row"] and a["tips"]["status"] in ("en", "split", "plain"))
    lines = [f"hero pages: {st['hero_ok']} of {len(pack_heroes)} render with the engine's stats "
             f"(failed {len(st['hero_failures'])})"]
    lines += [f"  failed: {s}: {why}" for s, why in st["hero_failures"][:20]]
    if not app.db.execute("SELECT 1 FROM heroes LIMIT 1").fetchone():
        lines.append(f"  the cache has no heroes: {BUILD_HEROES}")
    lines.append(f"hero stats: {got} of {expected} grid rows in the cache")
    lines.append(f"attributes: {len(attrs)} engine keys; {named} with an English client name, "
                 f"{len(attrs) - named - no_row} not translated, {no_row} with no client row")
    ok = (st["hero_ok"] == len(pack_heroes) and not st["hero_failures"] and got == expected and bool(attrs))
    return lines, ok


def skills_lines(app, pack_heroes):
    """The skills line of the Outcome table (the same text as `python -m gamelab.web.skills --count`, from the cache) and its
    detail lines, and whether they pass. A pack hero with no `hero_skills` row is a failure; the page says so."""
    from gamelab.web import build, skills
    docs, gl = build.load_skill_docs(app.db)
    ids = {h["id"] for h in pack_heroes}
    docs = {k: v for k, v in docs.items() if k in ids}
    if not docs:
        return [f"  the cache has no skills: {BUILD_SKILLS}"], False
    line, details, ok = skills.summarize(docs, gl, len(pack_heroes))
    lines = [line] + details
    for hid in sorted(ids - set(docs))[:10]:
        lines.append(f"  failed: hero {hid}: no skills in the cache")
    return lines, ok and len(docs) == len(ids)


def picture_lines(app):
    """The glossary pictures line (WEB-6) and whether it passes. A keyword whose stored path is `UI/Icon/...` counts when the
    rendered `/glossary` holds its `<img src="/pic/KEY">` and a `route` call for the key answers 200 image/png. A key is
    "not in the art folder" only when nothing is at its path (`server.pic_state` says `missing`) and does not fail; a file
    that is there and not shown (refused: not a PNG, too large, a symlink out, a path not ending `.png`; or not on the page
    or the route) fails. `picture-only` is the entries of kind `picture`; `linked` the keys some hero skill text links to."""
    from gamelab.web import build, server, skills
    entries = hero_pages.load_glossary(app)[0]
    if not entries:
        return ["glossary pictures: no glossary"], True
    with_pic = sorted(k for k, v in entries.items() if v.get("pic"))
    page = ui.render(hero_pages.glossary_doc(app))
    docs, _ = build.load_skill_docs(app.db)
    linked = set(skills.link_keys(skills.doc_texts(docs)))
    shown, absent = set(), set()
    for k in with_pic:
        if server.pic_state(app, k)[0] == "missing":
            absent.add(k)
        status, ctype, _ = server.route(app, f"/pic/{k}", {})
        if f'src="/pic/{k}"' in page and (status, ctype) == (200, "image/png"):
            shown.add(k)
    only = [k for k in with_pic if entries[k]["kind"] == "picture"]
    link = [k for k in with_pic if k in linked]
    line = (f"glossary pictures: {len(shown)} of {len(with_pic)} keys with a picture show it (not in the art folder "
            f"{len(absent)}); picture-only {len([k for k in only if k in shown])} of {len(only)}; linked from hero skills "
            f"{len([k for k in link if k in shown])} of {len(link)}")
    return [line], shown | absent == set(with_pic) and not (shown & absent)


def board_state(app, winners):
    """The counters of the `board:` line (see `board_lines`); `winners` the stages with a saved winner. The squares come
    from the cache's meta table: no key is a build before the board (`squares_key` False), "" the build's "none"."""
    raw = app.db.execute("SELECT value FROM meta WHERE key='squares'").fetchone()
    squares = {str(k): tuple(v) for k, v in json.loads(raw[0]).items()} if raw and raw[0] else None
    return {"art": art.load(app.db), "squares": squares, "squares_key": raw is not None, "winners": set(winners), "pages": 0,
            "tiles": 0, "drawn": 0, "absent": 0, "no_file": set(), "extra": [], "model": [], "undrawn": [], "bad_pages": [], "bad_tiles": [], "rows": 0, "no_row": [],
            "full": 0, "partial": 0, "short": [], "placed": 0, "tokens": 0, "tables": 0, "table_stages": 0, "bad_tables": []}


def _unit_name(app, tid):
    from gamelab.web import extra_units
    if extra_units.fixed_name(tid):  # a turret or an illusion: its own name, whatever the cache calls it
        return extra_units.fixed_name(tid)
    if tid in extra_units.TWINS:  # a board tile names the twin, not the pair
        return extra_units.TWINS[tid]["name"]
    row = app.db.execute("SELECT name, status FROM names WHERE kind='unit' AND id=?", (tid,)).fetchone()
    if row and row[1] == "en" and row[0]:
        return " ".join(row[0].split())
    return "an unnamed unit"  # never a codename or an id on a board token (WEB-13)


def board_page(app, b, s, props):
    """Count what the document `props` of stage `s` says, against the cache and the art map, not against the page's own code.
    For every enemy: its unit id AND its cell against the stored lineup, its mark (each its own), its portrait and faction
    image against the art map for that unit (a URL exactly when the file exists, with that unit's), a non-empty
    name equal to the names table's. For a stage with a saved winner: the ids and kinds of the team's units against the winner's units in
    order, the ids and cells of those on the board against the units on a saved square, the
    face, faction and name of each; for a stage with candidates: the Saved teams rows against the candidates (hero
    ids, wins, token, the drawn row the best team's, a link for each). webui/src/parts/Board.jsx draws the cells: its test is webui/test."""
    row = app.db.execute("SELECT json FROM enemies WHERE stage=?", (s,)).fetchone()
    units = json.loads(row[0])["units"] if row else []
    data = app.site.stage(s)
    root, amap = getattr(app, "art_root", None), b["art"]
    foes, cards = props["foes"] or [], props["cards"]
    want = sorted((int(u["tid"]), int(u["cell"][0]), int(u["cell"][1])) for u in units)
    if (sorted((f["id"], *f["cell"]) for f in foes) == want and len({f["mark"] for f in foes} - {""}) == len(foes)
            and props["squares"] == sorted([list(c) for c in {tuple(c) for c in (b["squares"] or {}).values()}])):
        b["pages"] += 1
    else:
        b["bad_pages"].append(s)

    def need_files(tid):  # a unit on the page needs both files in the art folder
        if amap is None or art.url(amap, root, "unit", tid) is None or art.url(amap, root, "faction", tid) is None:
            b["no_file"].add(tid)

    def right(u):
        """The portrait, the faction and the name are the unit's."""
        return (all(u[key] == (art.url(amap, root, kind, u["id"]) if amap else None) for key, kind in (("face", "unit"), ("faction", "faction")))
                and u["name"] == _unit_name(app, u["id"]))

    for f in foes:
        b["tiles"] += 1
        need_files(f["id"])
        b["drawn"] += bool(f["face"])
        b["absent"] += amap is None or art.url(amap, root, "unit", f["id"]) is None
        if not right(f):
            b["bad_tiles"].append((s, f["id"]))
    if data["candidates"]:
        b["table_stages"] += 1
        if _teams_table(props["teams"], s, data):
            b["tables"] += 1
        else:
            b["bad_tables"].append(s)
    if s not in b["winners"] and cards:
        b["extra"].append(s)
    if s in b["winners"]:
        m = data["best"]["match"]
        pets_ = _board_pets(app, data["best"])
        units_ = [u for u in m["units"] if u[0] != "pet"] + (pets_ or [])
        mine, no_pet = (cards[0]["units"], cards[0]["no_pet"]) if len(cards) == 1 else ([], None)
        for u in mine:
            need_files(u["id"])
        if (no_pet == (pets_ is None) and [(u["kind"], u["id"], u["number"]) for u in mine] == [(u[0], u[1], n) for n, u in enumerate(units_, 1)]
                and all(map(right, mine))):
            b["rows"] += 1
        else:
            b["no_row"].append(s)
        sq = b["squares"] or {}
        known = [u for u in units_ if u[2] is not None and str(u[2]) in sq]
        w = data["best"]["winner"]
        slots = None if w["slots"] is None else list(w["slots"])
        heroes = [u[2] for u in units_ if u[0] == "hero"]
        if m["verdict"] != "matched" and slots is not None:  # no stored battle: the read model lists the heroes only
            slots_ok = slots[:len(w["order"])] == heroes
        else:  # the read model's units, with the pets the battle logged
            slots_ok = slots is None or slots in ([u[2] for u in m["units"] if u[0] in ("hero", "sub")], [u[2] for u in m["units"]])
        model = [u[1] for u in units_ if u[0] == "hero"] == list(w["order"]) and slots_ok
        if slots is None and m["verdict"] != "matched":  # unsaved: no run gave it squares, so none may have one
            model = model and all(u[2] is None for u in units_)
            b["partial"] += model
        elif len(known) == len(units_):
            b["full"] += 1
        else:
            b["undrawn"].append(s)
        if not model:
            b["model"].append(s)
        b["tokens"] += len(known)
        placed = [u for u in mine if u["cell"] is not None]
        if (sorted((u["id"], u["kind"], *u["cell"]) for u in placed) == sorted((u[1], u[0], *(int(x) for x in sq[str(u[2])])) for u in known)
                and all(map(right, placed))):
            b["placed"] += len(known)
        else:
            b["short"].append(s)


def _teams_table(rows, s, data):
    """Whether the Saved teams `rows` are the stage's candidates in order: hero ids, saved wins, token, the best
    team's row marked drawn and every row linking to its view."""
    cands, best = data["candidates"], data["best"]
    if len(rows) != len(cands):
        return False
    for got, c in zip(rows, cands):
        w = c["winner"]
        token = hashlib.sha1(f"{c['file']}\n{int(w['rank'])}".encode("utf-8")).hexdigest()[:12]  # the opaque name of the team
        if ([h["id"] for h in got["heroes"]] != [int(t) for t in w["order"]] or (got["won"], got["of"]) != (int(c["saved_wins"]), int(c["seeds"]))
                or got["token"] != token or got["drawn"] != (c["file"] == best["file"] and w["rank"] == best["winner"]["rank"])
                or got["href"] != f"/stage/{int(s)}?team={token}"):
            return False
    return True


def board_lines(app, st, pack_board=None):
    """The `board:` line (WEB-9) and whether it passes. It fails on a cache with no `art` key or no `squares` key (a build
    before the board: named as not built), on a page whose foe tokens, hexes or squares differ from the cache, on a tile
    whose image, faction image or name is not the unit's, on a shown unit with no portrait or faction file (a missing file
    is counted as "not in the art folder" and fails), on a page with no saved winner that shows a team, on a winner page
    whose team row is not the winner's units in order, on a team whose own tokens differ from the units on saved squares,
    on a saved team whose read-model units are not the winner's (order, slots) and on a Saved teams table that is not the
    candidates. With `pack_board` ({"art", "squares"} as tools.web.pack_board returns them) it also fails on a cache whose
    art map or squares are not the pack's; None compares nothing. A team counts as "squares not saved" only when it has no
    saved slots, no stored battle matched and no unit has a square; any other team must have a square for every unit, on
    the board."""
    b = st["board"]
    if b["art"] is None or not b["squares_key"]:
        what = "portrait map" if b["art"] is None else "squares row"
        return [f"board: not built (no {what}): {BUILD_STAGES}"], False
    line = (f"board: {b['pages']} of {st['stages']} stage pages draw every enemy of the lineup on the hex board; portraits "
            f"{b['drawn']} of {b['tiles']} enemy tiles (not in the art folder {b['absent']}); team row on {b['rows']} of "
            f"{len(b['winners'])} pages with a saved winner; team on the board {b['full']} of {len(b['winners'])} "
            f"(squares not saved {b['partial']}); own tokens on their cells {b['placed']} of {b['tokens']}; saved teams "
            f"table on {b['tables']} of {b['table_stages']} stages with a candidate")
    lines = []  # the failure details come first: the `board:` line is the last line
    for label, bad in (("pages whose enemy tokens, hexes or squares differ from the cache (id or place)", b["bad_pages"]),
                       ("tiles whose image, faction or name is not the unit's", b["bad_tiles"]), ("shown units with no portrait or faction file in the art folder",
                       sorted(b["no_file"])),
                       ("pages with no saved winner that show a team", b["extra"]),
                       ("saved teams whose units in the read model are not the saved winner's (order or squares)", b["model"]),
                       ("teams saved with squares that are not all on the board", b["undrawn"]), ("winner pages whose team row is not the winner's units", b["no_row"]),
                       ("teams whose tokens differ from the units on saved squares", b["short"]),
                       ("pages whose saved teams table is not the candidates", b["bad_tables"])):
        if bad:
            lines.append(f"  failed: {len(bad)} {label}: {bad[:5]}")
    if pack_board is not None:
        pa, ca = pack_board["art"], b["art"]
        paths = {(k, i) for k in ("unit", "faction") for i in {*pa.get(k, {}), *ca.get(k, {})}}
        off = sum(1 for k, i in paths if pa.get(k, {}).get(i) != ca.get(k, {}).get(i))
        if pa != ca:
            lines.append(f"  failed: the cache's art map is not the pack's ({off} of {len(paths)} unit and faction paths differ)")
        if (None if pack_board["squares"] is None else {k: tuple(v) for k, v in pack_board["squares"].items()}) != b["squares"]:
            lines.append("  failed: the cache's squares are not the pack's")
    lines.append(line)
    return lines, (len(lines) == 1 and b["pages"] == st["stages"] and b["rows"] == len(b["winners"])
                   and b["absent"] == 0 and b["placed"] == b["tokens"] and b["tables"] == b["table_stages"])


def account_lines(app):
    """The `saved teams of another account on the board` line and whether it passes (ENV-2): of every winning team of
    the saved results the site holds, how many fail `gamelab.accounts.result_is_of` for the cache's account, the
    `unlabelled` rule included (a result with no account recorded belongs to the `unlabelled` account). The test is
    made here, not by the site's own filter, so a filter that is removed or broken fails the line. No registry
    (the site has no uid): nothing counts."""
    from gamelab.accounts import result_is_of
    from gamelab.web.data import winners
    site = app.site
    teams = other = 0
    for entries in site._index()["by_stage"].values():
        for e in entries:
            inputs = e["inputs"] if isinstance(e["inputs"], dict) else {}
            acc = inputs.get("account") if isinstance(inputs.get("account"), dict) else {}
            try:
                n = len(winners(e["doc"], 1))
            except (KeyError, TypeError, AttributeError):
                n = 0
            teams += n
            if site.uid is not None and not result_is_of(acc, site.uid, getattr(site, "unlabelled", None)):
                other += n
    return [f"saved teams of another account on the board: {other} of {teams}"], other == 0


ROSTER_RUN = "run `.venv/bin/python -m tools.web account CAPTURES...`"
ROSTER_COLUMNS = {"quality": "Quality", "level": "Level", "season": "Season level"}


def roster_page(app):
    """`(rows, duplicates, unreadable, misnamed, headed)` of the document of /account, which is also drawn once, so that one React cannot
    draw raises. `rows` is `[(hero, quality, level, season level)]` of the heroes whose four values are whole numbers; `unreadable` counts the
    others, so none is skipped. `misnamed` counts the heroes whose name is not `hero_pages.hero_label` of the hero, or that link to a page
    which does not exist; `headed` is whether the three columns have their headings."""
    doc = account_pages.account_doc(app, {})
    ui.render(doc)
    roster = doc["props"]["roster"] or {"columns": [], "heroes": []}
    heroes = hero_pages.load_heroes(app.db)
    headed = ROSTER_COLUMNS.items() <= {c["key"]: c["label"] for c in roster["columns"]}.items()
    rows, unreadable, misnamed = [], 0, 0
    for h in roster["heroes"]:
        row = tuple(h.get(k) for k in ("id", "quality", "level", "season_level"))
        if not all(type(v) is int for v in row):
            unreadable += 1
            continue
        misnamed += h["page"] and (row[0] not in heroes or h["name"] != hero_pages.hero_label(heroes[row[0]]))
        rows.append(row)
    return rows, len(rows) - len({r[0] for r in rows}), unreadable, misnamed, headed


def roster_lines(app):
    """The `roster:` line (WEB-10) and whether it passes. With account rows of the current version it reads the document of /account once
    and compares every hero's quality, level and season level with the newest roster of the cache's login list (`account_levels`), which the
    rows did not come from. It passes when the document lists every roster hero exactly once with those three values, a hero with a page has
    its name by `hero_label`, the three columns are headed Quality, Level and Season level, the newest login of the list is at the cache's
    `account_login_ms`, and the row count equals the account rows' and the roster's. It fails when a value is missing or no whole number, on
    a hero listed twice, an extra hero, a page that cannot be drawn, a cache with rows and no login list, and on rows of another version.
    No rows passes only when the page has no hero either."""
    state, rows, meta = account.read_rows(app.db)
    try:
        listed_rows, dup, unreadable, misnamed, headed = roster_page(app)
    except Exception as ex:  # a page that raises is a failed check, not a crash
        return [f"  failed: /account does not render ({type(ex).__name__})",
                f"roster: not shown: /account raised: {ROSTER_RUN}"], False
    if state == "none":
        ok = not listed_rows and not unreadable
        lines = [] if ok else [f"  failed: {len(listed_rows) + unreadable} rows on /account with no account rows in the cache"]
        return lines + [f"roster: no account rows: {ROSTER_RUN}"], ok
    if state == "old":
        have = meta.get("account_version") or "unknown"
        return [f"roster: not shown: account rows of version {have}, this code reads {account.ACCOUNT_VERSION}: {ROSTER_RUN}"], False
    lv = levels.load(app.db)
    if lv is None:
        return [f"roster: no login list in the cache: {ROSTER_RUN}"], False
    newest = lv.newest
    try:
        stamped = lv.logins[-1][0] == int(meta.get("account_login_ms"))
    except (TypeError, ValueError):
        stamped = False
    equal = sum(1 for (h, q, lvl, ep) in listed_rows
                if h in newest and (q, lvl, ep) == (newest[h]["quality"], newest[h]["level"], newest[h]["epLevel"]))
    ids = [h for h, *_ in listed_rows]
    missing = len(set(newest) - set(ids))
    n = len(rows)

    def played(key):
        return sum(1 for r in rows.values() if r.get(key) is not None and r.get(key) == (r.get("played") or {}).get(key))
    lines = []
    for label, bad in (("rows the page lists twice", dup), ("rows of /account that cannot be read", unreadable),
                       ("rows whose hero name or link is not the row's hero", misnamed),
                       ("roster heroes the page does not list", missing),
                       ("listed rows that differ from the newest roster or are not in it", len(listed_rows) - equal - dup)):
        if bad > 0:
            lines.append(f"  failed: {bad} {label}")
    if not headed:
        lines.append("  failed: the table headers of /account are not Quality, Level and Season level for these values")
    if not stamped:
        lines.append("  failed: the newest login in the login list is not at the time of the cache's account_login_ms")
    lines.append(f"roster: {n} account rows of version {meta.get('account_version')} under rule {meta.get('account_rule')}; the engine "
                 f"played the login's level {played('level')}, season level {played('epLevel')}, quality {played('quality')} of {n}; "
                 f"/account lists {equal} of {n} with the newest login's quality, level and season level")
    ok = (n > 0 and not lines[:-1] and len(listed_rows) == n == len(newest) and equal == n and len(set(ids)) == n)
    return lines, ok


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _expected_records(lv, inputs, order):
    """`(source, {tid: record})` of a team with no stored battle, by the Design's rules written out again here (not
    `levels.team`): a what-if gives the newest login; a file with an `account` key is resolved by its named login time only;
    a file without one by the logins in the folders it lists, when the list holds a login of every folder the file names and
    every hero of the team has the same record in all of them."""
    newest = {t: lv.newest[t] for t in order if t in lv.newest}
    if inputs.get("what_if"):
        return "newest", newest
    if "account" in inputs:
        acc = inputs["account"]
        named = acc.get("login_ms") if isinstance(acc, dict) else None
        if not _is_int(named):
            return "newest", newest
        for ms, _folder, roster in reversed(lv.logins):
            if ms == named:
                return "login", {t: roster[t] for t in order if t in roster}
        return "newest", newest
    names = set()
    caps = inputs.get("captures")
    for c in caps if isinstance(caps, (list, tuple)) else []:
        if isinstance(c, str):
            part = c.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
            if part:
                names.add(part)
    found = [(ms, roster) for ms, folder, roster in lv.logins if folder in names]
    if not found or any(not any(folder == name for _ms, folder, _roster in lv.logins) for name in names):
        return "newest", newest  # no login at all, or a listed folder with no login of the account in the list
    for t in order:
        recs = [roster.get(t) for _ms, roster in found]
        if any(r is None for r in recs) or any(r != recs[0] for r in recs):
            return "newest", newest
    best = max(found, key=lambda f: f[0])
    return "captures", {t: best[1][t] for t in order}


def _history(app):
    """A read-only connection to the history store, or None when there is none."""
    path = Path(app.site.history_dir) / "battles.db"
    try:
        return sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) if path.is_file() else None
    except sqlite3.Error:
        return None


def _stored(hist, key, cache):
    """The hero record bytes of a stored battle, read with the check's own query, or None."""
    if key not in cache:
        out = None
        if hist is not None:
            try:
                row = hist.execute("SELECT hero_blobs FROM battles WHERE battle_key = ?", (key,)).fetchone()
                shas = json.loads(row[0]) if row and row[0] else None
                if isinstance(shas, list):
                    out = []
                    for sha in shas:
                        got = hist.execute("SELECT data FROM blobs WHERE sha256 = ?", (sha,)).fetchone() if isinstance(sha, str) else None
                        if got is None or got[0] is None:
                            out = None
                            break
                        out.append(bytes(got[0]))
            except (sqlite3.Error, ValueError, TypeError):
                out = None
        cache[key] = out
    return cache[key]


def _battle(raws, order, hero_decode):
    """`{tid: (bytes, record)}` of every hero of `order` among the decoded blobs, or None (no blobs, a hero missing, a tid
    twice). A blob `hero_decode` cannot read raises."""
    by = {}
    for raw in raws or []:
        rec = hero_decode(raw)
        if rec["tid"] in by:
            return None
        by[rec["tid"]] = (raw, rec)
    return by if by and all(t in by for t in order) else None


def levels_lines(app, st, hero_decode=None, use_ep=None):
    """The `levels:` line (WEB-10) and whether it passes. It renders the page of every saved team of every stage with a saved
    winner (the default page for the best, `?file=&rank=` for the others) and compares each hero tile with records derived
    here: the stored battle's hero records read with the check's own query and decoded by `hero_decode` (the pack's protobuf
    class), else the login list by the Design's rules written out again, then `tools.formation_card.display_level` with the
    rule's season-growth flag and the art map's level base. It passes when, in every view, the list of units is exactly the
    team's with the expected level and frame (none for a pet or subordinate), those with a cell are exactly the
    units on saved squares with the same, the levels' source is the expected one, no rule lacks a
    flag, and `levels.hero_record` equals `hero_decode` for every stored record and the stored record equals the login its
    file names (all nine fields). "The newest
    login", "no record" and "no frame file" are counted and do not fail. No login
    list passes only when no unit of any view shows a level or a frame. `use_ep` is `{rule: bool}` from the pack: when given,
    a login list whose flag for any of those rules differs or is missing fails, and the expected level uses the pack's flag;
    None compares nothing and the expected level uses the login list's flag."""
    b = st["board"]
    amap, root, squares = b["art"], getattr(app, "art_root", None), b["squares"] or {}
    has_key = app.db.execute("SELECT 1 FROM meta WHERE key = ?", (levels.KEY,)).fetchone() is not None
    lv = levels.load(app.db)
    if has_key and lv is None:
        return [f"levels: the login list in the cache cannot be read: {ROSTER_RUN}"], False
    flag_bad = sorted(r for r, f in (use_ep or {}).items() if lv is not None and lv.use_ep.get(r) != f)
    if lv is not None and hero_decode is None:
        return ["levels: not checked: no decoder for the pack's hero record was given (run the check with `tools.web check`)"], False
    cached = dict(app.db.execute("SELECT stage, rule FROM stages"))
    statuses = app.site.statuses()
    wanted = sorted(s for s, v in statuses.items() if v in ("every seed", "some seeds") and s in cached)
    base = amap.get("level_base") if amap else None
    bad = {k: set() for k in ("render", "cards", "tokens", "tag", "rule", "decode", "nocand")}
    n = Counter()
    src = Counter()
    hist, cache = (_history(app) if lv is not None else None), {}
    try:
        for s in wanted:
            try:
                cands = app.site.stage(s)["candidates"]
            except Exception:
                bad["render"].add(s)
                continue
            if not cands:
                bad["nocand"].add(s)
                continue
            n["stages"] += 1
            for i, c in enumerate(cands):
                n["teams"] += 1
                try:
                    _team_view(app, s, i, c, lv, hero_decode, hist, cache, amap, root, squares, base, cached.get(s), bad, n, src,
                               use_ep)
                except Exception:
                    bad["render"].add(s)
    finally:
        if hist is not None:
            hist.close()
    lines = []
    for label, key in (("stages with a team whose page does not render or whose values cannot be derived", "render"),
                       ("stages with a saved winner and no candidate", "nocand"),
                       ("stages whose team row differs from the team's units, levels and frames", "cards"),
                       ("stages whose own tokens differ from the units on saved squares, their levels and frames", "tokens"),
                       ("stages whose data-levels is not the expected source", "tag"),
                       ("stages whose attribute rule has no season-growth flag in the login list", "rule"),
                       ("stages with a stored hero record the pack's decoder cannot read", "decode")):
        if bad[key]:
            lines.append(f"  failed: {len(bad[key])} {label}: {sorted(bad[key])[:5]}")
    if flag_bad:
        lines.append(f"  failed: {len(flag_bad)} attribute rules whose season-growth flag in the login list differs from the "
                     f"pack's or is missing: {flag_bad[:5]}")
    if n["dec"] != n["dec_equal"]:
        lines.append(f"  failed: {n['dec'] - n['dec_equal']} stored hero records that differ from the pack schema's decode")
    if n["login"] != n["login_equal"]:
        lines.append(f"  failed: {n['login'] - n['login_equal']} stored hero records that differ from the login the result file names")
    clean = not lines
    if lv is None:
        lines.append(f"levels: no login list in the cache: {ROSTER_RUN}")
        return lines, clean
    if amap is None:
        lines.append(f"levels: no portrait map in the cache: {BUILD_STAGES}")
        return lines, clean
    lines.append(f"levels: {n['teams']} saved teams on {n['stages']} stages: levels from the stored battle {src['battle']}, the login "
                 f"the file names {src['login']}, the logins of the file's captures {src['captures']}, the newest login "
                 f"{src['newest']}; shown on {n['cards_shown']} of {n['cards']} team-row heroes and {n['tokens_shown']} of "
                 f"{n['tokens']} board heroes (no record {n['no_record']}); quality frames {n['framed']} of {n['tiles_rec']} "
                 f"(no frame file {n['no_frame']}); stored hero records equal the pack schema's decode {n['dec_equal']} of "
                 f"{n['dec']} and the named login's {n['login_equal']} of {n['login']}")
    return lines, clean


def _team_view(app, s, i, c, lv, hero_decode, hist, cache, amap, root, squares, base, rule, bad, n, src, pack_use=None):
    m = app.site.match(c["entry"], c["winner"])
    units = [u for u in m["units"] if u[0] != "pet"] + (_board_pets(app, dict(c, match=m)) or [])
    order = [t for kind, t, _ in units if kind == "hero"]
    query = dict(BOARD_VIEW) if i == 0 else dict(BOARD_VIEW, file=[c["file"]], rank=[str(c["winner"]["rank"])])
    with _no_pictures():  # this line reads no picture, so none is drawn for it
        page = pages.stage_doc(app, s, query)
    if page is None:
        raise ValueError("no page")
    ui.render(page)
    (card,), about = page["props"]["cards"], page["props"]["about"]
    if order != list(c["winner"]["order"]):
        bad["cards"].add(s)
    inputs = c["entry"].get("inputs")
    inputs = inputs if isinstance(inputs, dict) else {}
    tag, recs, flag = None, {}, None
    if lv is None:
        tag = "none" if order else None
    elif rule not in lv.use_ep:
        bad["rule"].add(s)
        tag = "none" if order else None
    else:
        flag, by = (pack_use[rule] if pack_use and rule in pack_use else lv.use_ep[rule]), None
        if m["rows"]:
            try:
                by = _battle(_stored(hist, m["rows"][0]["battle_key"], cache), order, hero_decode)
            except Exception:
                bad["decode"].add(s)
        if by is not None:
            source, recs = "battle", {t: by[t][1] for t in order}
            n["dec"] += len(order)
            for t in order:
                try:
                    n["dec_equal"] += levels.hero_record(by[t][0], lv.numbers) == by[t][1]
                except levels.LevelsError:
                    pass
            acc = inputs.get("account")
            named = acc.get("login_ms") if isinstance(acc, dict) else None
            roster = next((r for ms, _f, r in reversed(lv.logins) if ms == named), None) if _is_int(named) else None
            if roster is not None and not inputs.get("what_if"):
                n["login"] += len(order)
                n["login_equal"] += sum(1 for t in order if roster.get(t) == recs[t])
        else:
            source, recs = _expected_records(lv, inputs, order)
        src[source] += 1
        tag = source if amap is not None else None

    def expect(tid):
        rec = recs.get(tid)
        if rec is None:
            return None, None, None
        lvl = None
        if base:
            try:
                got = display_level(rec["level"], rec["epLevel"] if flag else 0, base)
            except TypeError:
                got = None
            lvl = str(got) if got else None
        return rec, lvl, art.url(amap, root, "frame", rec["quality"]) if amap else None

    cards_exp, toks_exp, hero_tiles = [], [], {"cards": [], "tokens": []}
    for kind, tid, slot in units:
        rec, lvl, frame = expect(tid) if kind == "hero" else (None, None, None)
        cards_exp.append((kind, tid, lvl, frame))
        if kind == "hero":
            hero_tiles["cards"].append((rec, frame))
        if slot is not None and str(slot) in squares:
            toks_exp.append((kind, tid, lvl, frame))
            if kind == "hero":
                hero_tiles["tokens"].append((rec, frame))
    read = [(u["kind"], u["id"], None if u["level"] is None else str(u["level"]), u["frame"], u["cell"] is not None) for u in card["units"]]
    cards_ok = [u[:4] for u in read] == cards_exp
    tokens_ok = [u[:4] for u in read if u[4]] == toks_exp
    tag_ok = (about["levels"] and about["levels"]["source"]) == tag
    for ok, key in ((cards_ok, "cards"), (tokens_ok, "tokens"), (tag_ok, "tag")):
        if not ok:
            bad[key].add(s)
    for key, ok in (("cards", cards_ok), ("tokens", tokens_ok)):
        tiles = hero_tiles[key]
        have = [(rec, frame) for rec, frame in tiles if rec is not None]
        n[key] += len(tiles)
        n["no_record"] += len(tiles) - len(have)
        n["tiles_rec"] += len(have)
        n["no_frame"] += sum(1 for _, frame in have if frame is None)
        if ok:
            n[key + "_shown"] += len(have)
            n["framed"] += sum(1 for _, frame in have if frame is not None)


@contextlib.contextmanager
def _no_pictures():
    """The stage page without its picture (`stage_cards.shown` draws one for the drawn team in either view)."""
    real = stage_cards.shown
    stage_cards.shown = lambda *a, **k: {"state": "none", "url": None, "why": "not drawn for this line", "info": None}
    try:
        yield
    finally:
        stage_cards.shown = real


def _file_problem(app, name):
    """None when the stage picture `name` is a WebP 1080 px wide of at least 5,000 bytes, else why not."""
    from PIL import Image
    from gamelab.web import mode_cards
    path = mode_cards.served_stage(app, name)
    if path is None:
        return "no file"
    if path.stat().st_size < 5000:
        return "under 5,000 bytes"
    try:
        with Image.open(path) as img:
            img.load()  # the header alone would pass a truncated file
            return None if img.format == "WEBP" and img.width == 1080 else f"{img.format} {img.width} px wide"
    except Exception:  # noqa: BLE001 - PIL raises several types for a broken file
        return "does not open"


def _template_units(order, own, template, tables, rule, searched):
    """[[kind, tid, slot]] of a team with no stored battle, from the pack documents alone (the rules of
    `tools.redraw_cards.picture` written out again): the heroes on the winner's own slots, else the template's; each
    hero's second units (`unit.sub` of the card tables) on the winner's entry after the heroes', else none; the pet units
    the rule gives the team (`card_rules.camp_pets`) on the winner's last entries when it holds one each, else on the
    template's `pet_start` when the file `searched` with the rule's pets (`inputs.pet_search`), else on the template's own."""
    slots = own if own is not None else template.get("hero_slots") or []
    units = [["hero", t, slots[i] if i < len(slots) else None] for i, t in enumerate(order)]
    for h in order:
        for sub in dict.fromkeys((tables["unit"].get(str(h)) or {}).get("sub") or []):
            k = len(units)
            units.append(["sub", sub, own[k] if own is not None and k < len(own) else None])
    want = card_rules.camp_pets(tables, rule, [u[1] for u in units])
    if own is not None and len(own) == len(units) + len(want):
        pets = zip(want, own[len(units):])
    elif searched:
        pets = zip(want, template.get("pet_start") or [])
    else:
        pets = [p for p in template.get("pets") or [] if p[0] in want]
    return units + [["pet", tid, slot] for tid, slot in pets]


def _board_pets(app, best):
    """[[`pet`, tid, slot]] the board of a saved team must show, from the cache's card documents (the rule of
    `gamelab.web.stage_cards.board_units` written out again): the stored battle's pets when they are the ones the rule gives,
    else the file's own; no square where the heroes have none. None when the pet or its square is not known."""
    m, w, inputs = best["match"], best["winner"], best["entry"]["inputs"]
    from gamelab.web import mode_cards
    try:
        tables = mode_cards._maker(app).tables(mode_cards.tables_path(app), app.art_root)  # the file, parsed once
        rule = best["entry"]["doc"]["rule"]
        if m["verdict"] == "matched":
            want = card_rules.camp_pets(tables, rule, [u[1] for u in m["units"] if u[0] != "pet"])
            logged = [list(u) for u in m["units"] if u[0] == "pet"]
            if sorted(u[1] for u in logged) == sorted(want):
                return logged
            return None if want or "pet_search" in inputs else []  # an old request's pet, which the engine removed
        own = None if w["slots"] is None else list(w["slots"])
        units = _template_units(list(w["order"]), own, stage_cards.templates(app)[inputs["template_hash"]], tables, rule,
                                "pet_search" in inputs)
        rest, pets = [u for u in units if u[0] != "pet"], [u for u in units if u[0] == "pet"]
        want = card_rules.camp_pets(tables, rule, [u[1] for u in rest])
        battle = inputs.get("battle") or {}
        moved = (battle.get("npcs") or battle.get("crystals")) and not (own and len(own) == len(units))
        if (moved or sorted(u[1] for u in pets) != sorted(want) or {u[2] for u in pets} & {u[2] for u in rest}
                or any(str(u[2]) not in app.squares for u in pets)):
            return None
        return pets if own is not None else [[k, t, None] for k, t, _s in pets]
    except (OSError, ValueError, KeyError, TypeError, AttributeError, card_rules.CardError, mode_cards.CardUnavailable):
        return None


def _card_problems(app, s, best, heading, board_card, digest_, pack_cards, squares):
    """What differs between the picture `digest_` of a stage page and the page's team: the card built again must hash to
    it, and that card is compared with sources the picture did not come from."""
    from gamelab.web import mode_cards
    rule = app.db.execute("SELECT rule FROM stages WHERE stage=?", (s,)).fetchone()[0]
    own = (pages.team_levels(app, best, rule) or {}).get("heroes", {})
    m = app.site.match(best["entry"], best["winner"])
    levels_ = {t: own.get(t, (None, None))[0] for k, t, _ in m["units"] if k == "hero"}
    try:
        card, _info = stage_cards.card_for(app, s, best, best["match"], heading, levels_)
    except mode_cards.CardUnavailable as ex:
        return [f"no card: {ex}"]
    bad = [] if mode_cards.digest(card) == digest_ else ["digest"]
    units, w = card["units"], best["winner"]
    template = (((pack_cards["templates"] or {}).get("templates") or {})
                .get((best["entry"].get("inputs") or {}).get("template_hash"))) or {}
    drawn_units = [[u["kind"], u["tid"], u["slot"]] for u in units]
    if m["verdict"] == "matched":
        want = card_rules.camp_pets(pack_cards["tables"], rule, [x[1] for x in m["units"] if x[0] != "pet"])
        if drawn_units != [list(x) for x in m["units"] if x[0] != "pet" or want]:  # the engine removes a pet no rule gives
            bad.append("units")
        if sorted(x[1] for x in drawn_units if x[0] == "pet") != sorted(want):
            bad.append("pets")
    else:
        want_units = _template_units(list(w["order"]), None if w["slots"] is None else list(w["slots"]), template,
                                     pack_cards["tables"], rule, "pet_search" in best["entry"]["inputs"])
        for kind, label in (("hero", "squares"), ("sub", "second units"), ("pet", "pets")):
            if [x for x in drawn_units if x[0] == kind] != [x for x in want_units if x[0] == kind]:
                bad.append(label)
    for u in units:  # the drawer places a unit by its cell, not its slot
        cell = None if u["slot"] is None else (squares or {}).get(str(u["slot"]))
        if (None if u["cell"] is None else list(u["cell"])) != (None if cell is None else list(cell)):
            bad.append("cells")
            break
    shown = {u["id"]: u["level"] for u in board_card["units"] if u["kind"] == "hero"}
    drawn = {u["tid"]: u["look"]["level"] for u in units if u["kind"] == "hero"}
    if drawn != {t: shown.get(t) for t in drawn}:
        bad.append("levels")
    a = pages.artifact_of(app, best)
    pair = (a["id"], a["level"]) if a["state"] == "known" else None
    if a["state"] == "unknown":  # not recorded with the team: the template's
        pair = tuple(template.get("artifact") or (None, None))
    got = card["artifact"]
    if (None if got is None or got["id"] is None else (got["id"], got["level"])) != (None if pair is None or pair[0] is None else pair):
        bad.append("artifact")
    row = app.db.execute("SELECT json FROM enemies WHERE stage=?", (s,)).fetchone()
    want = sorted((u["tid"], list(u["cell"])) for u in (json.loads(row[0])["units"] if row else []))
    if sorted((u["tid"], u["cell"]) for u in card["enemies"]) != want:
        bad.append("enemies")
    return bad


def _cards(page):
    """(the top card, [each other card]) of a stage's document; None when the first card is another search's, so that it never stands in for it."""
    cards = page["props"]["cards"] if page else []
    top = cards[0] if cards and cards[0]["tag"] not in ("earlier", "later") else None
    return top, cards[1:] if top else cards


def _digest(card):
    """The name of a card's picture, None where it shows its board."""
    got = DIGEST.fullmatch((card["picture"] or {}).get("url") or "") if card else None
    return got and got.group(1)


def _why(page, key="picture"):
    """Why a page has no picture, from its closed fold; None when it does not say it."""
    said = (page and page["props"]["about"][key]) or ""
    return said.partition(": ")[2].rstrip(".") if said.startswith("No picture: ") else None


def _drawn(app, s, page, wait, query=None):
    """`page`, made again while it says a picture is still being drawn, for at most `wait` seconds."""
    until = time.time() + (DRAW_WAIT_SECONDS if wait is None else wait)
    while page is not None and any((c["picture"] or {}).get("state") == "drawing" for c in page["props"]["cards"]) and time.time() < until:
        time.sleep(0.5)
        page = pages.stage_doc(app, s, query)
    return page


def formation_lines(app, st, pack_cards, wait=None):
    """The `formation cards:` line (WEB-13) and whether it passes. For every stage with a best team its default page shows
    the picture, or the board with a `No picture:` reason in About; the picture opens as a WebP 1080 px wide; the card
    built again hashes to its name and agrees with the stored battle (else the winner's or the template's squares), the
    board view's levels, the page's artifact and the cache's enemies. Every stage page holds the live area. It also fails
    when the cache's `card_tables.json` or `card_templates.json` is not `pack_cards`' document. A board passes only for a
    reason in `OWN_REASONS` (it belongs to that one saved result); any other reason is listed and fails."""
    from gamelab.web import mode_cards
    lines, why = [], Counter()
    bad_files, bad_cards, neither, not_own = [], [], [], []
    for key, name in (("tables", "card_tables.json"), ("templates", "card_templates.json")):
        try:
            stored = json.loads(mode_cards.tables_path(app).with_name(name).read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            stored = None
        if stored is None or pack_cards[key] is None or stored != json.loads(json.dumps(pack_cards[key])):
            lines.append(f"  failed: the cache's {name} is not the pack's document: {BUILD_STAGES}")
    total = pictures = opened = right = 0
    for s in sorted(st["board"]["winners"] & set(st["cards"])):
        best = app.site.stage(s)["best"]
        if not best:
            continue
        total += 1
        default, board_page_ = st["cards"][s]
        default = _drawn(app, s, default, wait)
        top = _cards(default)[0]
        got = _digest(top)
        if got is None:
            text = _why(default)
            if top is None or top["picture"] is not None or text is None:
                neither.append(s)
                continue
            if text not in OWN_REASONS:
                not_own.append(s)
            why[re.sub(r"[0-9]+", "N", text)] += 1
            continue
        pictures += 1
        problem = _file_problem(app, got)
        if problem is None:
            opened += 1
        else:
            bad_files.append((s, problem))
        try:
            problems = _card_problems(app, s, best, default["props"]["heading"], board_page_["props"]["cards"][0], got, pack_cards, st["board"]["squares"])
        except Exception as ex:  # noqa: BLE001 - a value that raises is a failed card, not a crash
            problems = [type(ex).__name__]
        if problems:
            bad_cards.append((s, ", ".join(problems)))
        else:
            right += 1
    for label, bad in (("stage pages with neither a picture nor the board and the reason", neither),
                       ("pictures that do not open as WebP 1080 px wide", bad_files),
                       ("pictures that are not the card of the page's team", bad_cards),
                       ("best teams with no picture for a reason that is not the saved result's own", not_own)):
        if bad:
            lines.append(f"  failed: {len(bad)} {label}: {bad[:5]}")
    if st["live"] != st["stages"]:
        lines.append(f"  failed: {st['stages'] - st['live']} stage pages without the live area")
    ok = not lines
    lines += [f"  board instead: {n} x {reason}" for reason, n in sorted(why.items())]
    lines.append(f"formation cards: {pictures} of {total} best teams show the design A picture (the board instead "
                 f"{sum(why.values())}); {opened} of {pictures} pictures open as WebP 1080 px wide; {right} of {pictures} are "
                 f"the card of the page's team (units, squares, levels, artifact, enemies); live area on {st['live']} of "
                 f"{st['stages']} stage pages")
    return lines, ok


def _expected_second(cands, runs, started):
    """(candidate, relation) the page should show under the best; (None, "undated") when another file holds another team
    but neither its search nor the best's is dated; else None: the rule of `gamelab.web.data.other_search`
    written again. `cands` in the read model's order, the first is the best; `runs` each one's run id or None; `started`
    {run id: `started_at`}. Each other file speaks through its first candidate, unless that is the best team again.
    The rule is written here again, not imported from `data`, so that a mistake there fails the line."""
    def default_squares(c):  # WEB-14: played on its template's squares; a file names them on a ranking row since then
        doc, w = c["entry"]["doc"], c["winner"]
        if w["slots"] is None:
            return "start" not in doc
        return sorted(w["team"]) not in [sorted(p["team"]) for p in doc.get("placed") or []]

    def same_team(a, b):  # the squares may differ only when one names none and both are the template's
        x, y = a["winner"], b["winner"]
        if [list(x["order"]), x["artifact"], x["level"]] != [list(y["order"]), y["artifact"], y["level"]]:
            return False
        if x["slots"] is None or y["slots"] is None:
            return x["slots"] is y["slots"] or default_squares(a) and default_squares(b)
        return list(x["slots"]) == list(y["slots"])

    def date(i):
        at = started.get(runs[i])
        return at if type(at) is int and at > 0 else None

    mine, seen, earlier, later, undated = date(0), {cands[0]["file"]}, [], [], False
    for i, c in enumerate(cands):
        if c["file"] in seen:
            continue
        seen.add(c["file"])
        at = date(i)
        if same_team(c, cands[0]):
            continue
        if mine is not None and (at is None or at < mine):
            earlier.append((at is None, -(at or 0), i))  # the newest, a dated one before an undated one
        elif at is not None and (mine is None or at > mine):
            later.append((at, i))  # the oldest
        elif mine is None:  # and `at` is None
            undated = True
    if earlier:
        return cands[min(earlier)[-1]], "earlier"
    if later:
        return cands[min(later)[-1]], "later"
    return (None, "undated") if undated else None


def second_lines(app, st, wait=None):
    """The `second cards:` line (WEB-13) and whether it passes. For every stage with a best team it derives the second
    card itself (each candidate's run from `Site.match`, the run's `started_at` by its own query, the rule again) and
    reads the default page: exactly that card, its relation, its `details` link and the picture of that team's own
    `?team=` view; else no second card. A board in its place passes only when that view shows the board too, for a reason
    in `OWN_REASONS`. It does not compare the second picture with the team's units: the own view is what it is held to."""
    hist = _history(app)
    started = {}
    try:
        if hist is not None:
            started = dict(hist.execute("SELECT run_id, started_at FROM runs"))
    finally:
        if hist is not None:
            hist.close()
    want, shown, one, undated, why = Counter(), 0, 0, 0, Counter()
    bad = []
    for s in sorted(st["board"]["winners"] & set(st["cards"])):
        try:
            cands = app.site.stage(s)["candidates"]
            if not cands:
                continue
            runs = [app.site.match(c["entry"], c["winner"])["run_id"] for c in cands]
            expected = _expected_second(cands, runs, started)
            default = _drawn(app, s, st["cards"][s][0], wait)
            top, others = _cards(default)
            if expected is None or expected[0] is None:
                if others or not top:
                    bad.append((s, "a second card that is not expected" if others else "no top card"))
                else:
                    one += 1
                    undated += expected is not None
                continue
            cand, relation = expected
            want[relation] += 1
            if len(others) != 1:
                bad.append((s, f"{len(others)} second cards"))
                continue
            card = others[0]
            token = hashlib.sha1(f"{cand['file']}\n{int(cand['winner']['rank'])}".encode("utf-8")).hexdigest()[:12]
            own = _drawn(app, s, pages.stage_doc(app, s, {"team": [token]}), wait, {"team": [token]})
            got = _digest(card)
            problems = [label for label, right in (
                ("relation", card["tag"] == relation),
                ("team", card["token"] == token),
                ("link", card["href"] == f"/stage/{int(s)}?team={token}"),
                ("picture", got == _digest(_cards(own)[0]))) if not right]
            if not problems and got is None:
                text = _why(own)
                if text in OWN_REASONS and card["picture"] is None:
                    why[re.sub(r"[0-9]+", "N", text)] += 1
                    continue
                problems = ["no picture"]
            if problems:
                bad.append((s, ", ".join(problems)))
            else:
                shown += 1
        except Exception as ex:  # noqa: BLE001 - a value that raises is a failed card, not a crash
            bad.append((s, type(ex).__name__))
    lines = [f"  failed: {len(bad)} stage pages with a wrong second card: {bad[:5]}"] if bad else []
    ok = not lines
    lines += [f"  second card's board instead: {n} x {reason}" for reason, n in sorted(why.items())]
    more = (f" ({undated} of them {'has' if undated == 1 else 'have'} another team, but neither search is dated)"
            if undated else "")
    lines.append(f"second cards: {shown} of {sum(want.values())} stages whose saved results hold another search's team show "
                 f"it under the best (earlier {want['earlier']}, later {want['later']}), each the picture of that team's own "
                 f"view; {one} other pages with a best team show one card{more}")
    return lines, ok


# Of the `Skip` reasons of `tools.redraw_cards.picture`, only this one is about the saved result alone. The others
# (no_record, card_error, no_template, too_many_heroes, no_square, no_enemies) can come from the cache, the card tables or
# the templates file, so they fail the line.
OWN_REASONS = (redraw_cards.REASONS["what_if"],)
MODE_REASONS = {"the site cache's hero records are not this account's": "another account's hero records"}


def _no_picture(tech):
    """Why a team of a result page has no picture, from its part of the page's Details; None when that does not say it."""
    return next((n.removeprefix("No picture: ") for n in tech["notes"] if n.startswith("No picture: ")), None)


def mode_team_lines(app):
    """The inventory of the mode pages' teams (WEB-13): how many are design A pictures, why the others are the page's own
    board or row, and the size of the picture folder. Never fails; [] without a modes folder."""
    from gamelab.web import mode_cards, modes, modes_pages
    root = getattr(app, "modes_root", None)
    if root is None or not Path(root).is_dir():
        return []
    teams = pictured = 0
    why = Counter()
    for account in modes.accounts(root):
        for res in modes.read_all(root, account):
            if res["error"] is not None or not res["name"]:
                continue
            try:
                props = modes_pages.result_doc(app, account, res["name"], {})["props"]
            except Exception:  # noqa: BLE001 - modes_lines names the file
                continue
            for team, tech in zip(props.get("teams", []), props["details"]["teams"]):
                teams += 1
                if team["picture"] and team["picture"]["state"] == "ready":
                    pictured += 1
                    continue
                text = "still being drawn" if team["picture"] else (_no_picture(tech) or "no reason given").rstrip(".")
                why[re.sub(r"[0-9]+", "N", MODE_REASONS.get(text, text))] += 1
    reasons = ", ".join(f"{n} x {t}" for t, n in sorted(why.items(), key=lambda kv: (-kv[1], kv[0])))
    folder = mode_cards.out_root(app) if app.art_root is not None or getattr(app, "cards_root", None) else None
    files = [f for f in folder.rglob("*") if f.suffix in (".webp", ".png") and f.is_file()] if folder else []
    return [f"mode teams: {pictured} of {teams} teams on the mode pages are design A pictures; {teams - pictured} are the "
            f"page's own board or row" + (f": {reasons}" if reasons else ""),
            f"picture files: {len(files)} files, {round(sum(f.stat().st_size for f in files) / 1e6)} MB in the site's "
            "picture folder"]


def run_replays(app, runner, n, out=print, within=900):
    """Replay the best team of the first `n` replayable stages (ID order) through `runner`; compare with the newest
    recheck reports of the current engine. Returns (jobs, done, compared, equal, unplayed): `unplayed` counts the done
    jobs that replayed no battle of the current pack."""
    from gamelab.web.data import _key
    site = app.site
    picks = []
    for s in site.stages_saved():
        d = site.stage(s)
        if d["best"] and d["best"]["match"]["replay"]:
            picks.append((s, d["best"]))
        if len(picks) >= n:
            break
    jobs = [(s, b, runner.submit(b["match"]["rows"], {"stage": s})) for s, b in picks]
    end = time.monotonic() + within
    done = compared = equal = unplayed = 0
    report = site.now_report()
    for s, b, j in jobs:
        while time.monotonic() < end:
            j = runner.get(j["id"])
            if j["state"] not in ("queued", "running"):
                break
            time.sleep(0.2)
        if j["state"] != "done":
            continue
        done += 1
        if not any(x["kind"] in REPLAYED for x in j["result"]["battles"]):
            unplayed += 1
        team = (report or {}).get((b["file"], s, _key(b["winner"])))
        if not team:
            continue
        mine = {x["key"][:12]: x["new"] for x in j["result"]["battles"]}
        for x in team.get("battles") or []:
            if x["key"][:12] in mine and x.get("new") is not None:
                compared += 1
                equal += mine[x["key"][:12]] == x["new"]
    return len(jobs), done, compared, equal, unplayed


BEING_WRITTEN_SECONDS = 10  # an invalid-JSON file saved within this long of the check is a search still writing it


DRAW_WAIT_SECONDS = 180  # how long the check waits for the pictures of one page to be drawn


def _wide_webp(path):
    """True when the file decodes as a WebP at least 500 px wide."""
    from PIL import Image
    try:
        with Image.open(path) as img:
            img.load()  # the header alone would pass a truncated file
            return img.format == "WEBP" and img.width >= 500
    except Exception:  # noqa: BLE001 - PIL raises several types for a broken file
        return False


def _picture_problem(app, account, props):
    """None when every team of a result page's document has a picture that opens as a WebP of sensible size (at least 500 px wide and
    5000 bytes), or its units with the plain reason it has no picture; "drawing" when a picture is still being made; else the reason
    it fails, in words."""
    from gamelab.web import mode_cards
    if not props["teams"]:
        return "its page holds no team"
    if any(t["picture"] and t["picture"]["state"] == "drawing" for t in props["teams"]):
        return "drawing"
    for team, tech in zip(props["teams"], props["details"]["teams"]):
        if team["picture"]:
            path = mode_cards.served(app, account, team["picture"]["url"].rpartition("/")[2].removesuffix(".webp"))
            if path is None or path.stat().st_size < 5000 or not _wide_webp(path):
                return "a picture is not a WebP of sensible size"
        elif not team["units"] or not _no_picture(tech):
            return "a team has neither a picture nor the reason it has none"
    return None


def modes_lines(app, wait=DRAW_WAIT_SECONDS, sleep=None):
    """The `modes:` line (WEB-12) and whether it passes: every `.json` file under the work folder's `modes/<account>/` is
    drawn as `/modes/<account>/<name>` (`modes_pages.result_doc`, handed the account's files read once, not once per
    page); it renders when the file has no error of its own, the renderer takes its document and that holds a team. A file that does not is named
    with its reason, and fails the check. A file that is not valid JSON and was saved less than `BEING_WRITTEN_SECONDS` ago
    is a search still writing it: it is left out of the count and the line says how many (`; S being written, skipped`).
    An app with no modes folder set (`modes_root` None, as most tests build it) prints nothing and passes; one whose folder
    is missing prints 0 of 0."""
    from gamelab.web import modes, modes_pages, ui
    root = getattr(app, "modes_root", None)
    if root is None:
        return [], True
    if not Path(root).is_dir():
        return ["modes: no modes folder: 0 of 0 result files render"], True
    now = modes_pages._now(app)
    total, good, skipped, bad = 0, 0, 0, []
    for account in modes.accounts(root):
        results = modes.read_all(root, account)
        roster, _, _ = modes_pages._roster(app, account, modes_pages._newest_result_login(app, account, results))
        loaded = (results, modes.classify(results, roster, now))
        for res in results:
            if (res["error"] or "").startswith("not valid JSON") and res["mtime"] is not None \
                    and now - res["mtime"] < BEING_WRITTEN_SECONDS:
                skipped += 1
                continue
            total += 1
            problem = None
            if res["error"] is None:
                import time
                until = time.time() + wait
                while True:
                    try:
                        doc = modes_pages.result_doc(app, account, res["name"], {}, loaded) if res["name"] else None
                        problem = (_picture_problem(app, account, doc["props"]) if doc and doc["props"]["state"] == "shown"
                                   else "its page holds no team")
                        if problem is None:
                            ui.render(doc)
                    except Exception as ex:
                        problem = f"raised {type(ex).__name__}"
                    if problem != "drawing" or time.time() >= until:
                        break
                    (sleep or time.sleep)(1)
                if problem == "drawing":
                    problem = f"a picture was still being drawn after {wait} s"
            if res["error"] is None and problem is None:
                good += 1
            else:
                bad.append(f"  failed: {account}/{res['file']}: {res['error'] or problem}")
    tail = f"; {skipped} being written, skipped" if skipped else ""
    return [f"modes: {good} of {total} result files render{tail}"] + bad, good == total


def run_check(app, pack_stages, replay=0, runner=None, out=print, pack_heroes=None, pack_board=None, hero_decode=None,
              use_ep=None, pack_cards=None):
    """Print the five lines, then (with `pack_heroes`) the three hero lines; returns the exit code. `hero_decode` (bytes to
    the nine fields of a `msg.Hero`, from the pack's protobuf class) is what the `levels:` line decodes stored records with; `use_ep` (`{rule: bool}` from the pack) is what it compares the
    login list's season-growth flags with (None compares nothing)."""
    with app.site.held():
        st, failures = render_all(app, pack_stages, pack_heroes=pack_heroes)
        summary = app.site.summary()
        jobs = done = compared = equal = unplayed = 0
        if replay:
            jobs, done, compared, equal, unplayed = run_replays(app, runner, replay)
        out(f"stage pages: {st['ok']} of {st['stages']} render with the engine's enemy lineup (failed {len(failures)})")
        for s, why in failures[:20]:
            out(f"  failed: {s}: {why}")
        out(f"english: {st['cjk_pages']} of {st['pages']} pages hold a CJK character")
        for f, n in sorted(st["fields"].items()):
            out(f"  {n} pages from {f}")
        out(f"saved winners: best shown on {st['shown']} of {st['expected']} stages that have one")
        out(f"replayable: {summary['replayable']} of {summary['with_winner']} best winners matched to stored battles")
        out(f"replay sample: {done} of {replay} jobs finish; compared {compared} battles, {equal} equal"
            + (f"; {unplayed} jobs replayed no battle of this pack" if unplayed else ""))
        hero_ok = True
        if pack_heroes is not None:
            lines, hero_ok = hero_lines(app, st, pack_heroes)
            for t in lines:
                out(t)
            sk_lines, sk_ok = skills_lines(app, pack_heroes)
            for t in sk_lines:
                out(t)
            syn_lines, syn_ok = synergy_lines(app, st, pack_heroes)
            for t in syn_lines:
                out(t)
            lore_out, lore_ok = lore_lines(app, st, pack_heroes)
            for t in lore_out:
                out(t)
            story_out, story_ok = story_lines(app, st)
            for t in story_out:
                out(t)
            pic_out, pic_ok = picture_lines(app)
            for t in pic_out:
                out(t)
            reg_out, reg_ok = regions_lines(app, st)
            for t in reg_out:
                out(t)
            head_out, head_ok = head_lines(app, st)
            for t in head_out:
                out(t)
            unl_out, unl_ok = unlisted_lines(app, st)
            for t in unl_out:
                out(t)
            sea_out, sea_ok = search_lines(app, st)
            for t in sea_out:
                out(t)
            hero_ok = hero_ok and sk_ok and syn_ok and lore_ok and story_ok and pic_ok and reg_ok and head_ok and unl_ok and sea_ok
        acct_out, acct_ok = account_lines(app)
        for t in acct_out:
            out(t)
        try:
            roster_out, roster_ok = roster_lines(app)
        except Exception as ex:  # a value that raises is a failed line, not a crash
            roster_out, roster_ok = [f"roster: not shown: the check raised {type(ex).__name__}"], False
        for t in roster_out:
            out(t)
        try:
            levels_out, levels_ok = levels_lines(app, st, hero_decode, use_ep)
        except Exception as ex:  # a page or a value that raises is a failed line, not a crash
            levels_out, levels_ok = [f"levels: not shown: the check raised {type(ex).__name__}"], False
        for t in levels_out:
            out(t)
        board_out, board_ok = board_lines(app, st, pack_board)
        for t in board_out:
            out(t)
        card_ok = True
        if pack_cards is not None:
            card_out, card_ok = formation_lines(app, st, pack_cards)
            second_out, second_ok = second_lines(app, st)
            card_ok = card_ok and second_ok
            for t in card_out + second_out:
                out(t)
        modes_out, modes_ok = modes_lines(app)
        for t in modes_out:
            out(t)
        if pack_cards is not None:
            for t in mode_team_lines(app):
                out(t)
        ok = (card_ok and hero_ok and board_ok and modes_ok and acct_ok and roster_ok and levels_ok and st["ok"] == st["stages"] and not failures and st["cjk_pages"] == 0 and st["shown"] == st["expected"]
              and jobs == replay and done == replay and unplayed == 0 and equal == compared
              and (replay == 0 or compared > 0))
        return 0 if ok else 1
