"""HTML of the lore pages (WEB-4 step 7): `/lore`, `/lore/archive`, `/lore/archive/<group>`, `/lore/cases` and the
"Stories" section of `/hero/<id>`, read from the cache only (`lore_docs`, written by `tools.web build --part lore`).

Why: the lore part stores the client's own English text (gamelab/web/lore.py); these pages show it. The server process
never loads lupa or the host. Rules (ours): every stored string goes through `html.escape` or `richtext.to_html` (which
escapes). A text whose status is not `en`, `split` or `plain` shows "not translated in the language table", never its
source. `?g=f` shows the female text where the client's text differs by gender; anything else shows male. Every sentence
that holds a count takes it from the stored rows, so a rebuilt cache changes the page and nothing here claims a number.
The unlock of a hero story is the client's own rule (READ IN CODE `hu_game_common3.lua` 72983-73004, 73255-73320):
open at once when `IsDefaultUnlock`, else at the `Trust` of the `TrustReward` row whose `UnlockStoryID` is the story's
position in the hero's list (0 when no row names it).
"""
import json
import re
from urllib.parse import quote, urlencode

from gamelab.web import build, hero_pages, richtext
from gamelab.web.pages import e, hosted, layout, public

BUILD_LORE = "run `.venv/bin/python -m tools.web build --part lore`"
SHOWN = hero_pages.SHOWN
NOT_TRANSLATED = hero_pages.NOT_TRANSLATED


def gender(query):
    """`f` for `?g=f`, else `m`."""
    return "f" if hero_pages.first(query, "g") == "f" else "m"


def picked(t, g):
    """The English of a stored text for gender `g` (`f` only when the client's text differs)."""
    return t.get("f", t["en"]) if g == "f" else t["en"]


def show(app, t, g, empty="-"):
    """HTML of a stored lore text {"en", "f", "status"}: the client's rich text made safe, the not-translated note, or
    `empty` for an empty text (an empty title is not a miss)."""
    if not t or t.get("status") == "empty":
        return f'<span class="muted">{e(empty)}</span>'
    if t["status"] not in SHOWN:  # the cache stores no text for a miss or a placeholder
        return f'<span class="muted">{NOT_TRANSLATED}</span>'
    if not picked(t, g):
        return f'<span class="muted">{e(empty)}</span>'
    return richtext.to_html(picked(t, g), links(app)[1])[0]


def links(app):
    """({key: entry}, {key: label}) of the link keys on the lore pages: the lore part's own rows win a shared key. Read
    once per `App`; the label is the entry's English tip text (empty for a picture-only key)."""
    got = getattr(app, "lore_links_cache", None)
    if got is None:
        entries = build.load_lore_links(app.db)
        labels = {k: (v["en"] if v["status"] in SHOWN else "") for k, v in entries.items()
                  if v["kind"] != "none" and hero_pages.KEY.match(k)}
        got = app.lore_links_cache = (entries, labels)
    return got


def is_shown(t):
    return bool(t) and t.get("status") in SHOWN and bool(t.get("en"))


def docs(app, kind, parent=None):
    """[(id, parent, ord, doc)] of a kind in stored order."""
    if parent is None:
        got = app.db.execute("SELECT id, parent, ord, json FROM lore_docs WHERE kind=? ORDER BY ord, id", (kind,))
    else:
        got = app.db.execute("SELECT id, parent, ord, json FROM lore_docs WHERE kind=? AND parent=? ORDER BY ord, id",
                             (kind, parent))
    return [(r[0], r[1], r[2], json.loads(r[3])) for r in got]


def built(app):
    return app.db.execute("SELECT 1 FROM lore_docs LIMIT 1").fetchone() is not None


def no_build(app, title):
    return layout(title, f'<p class="muted">The cache has no lore rows: {e(BUILD_LORE)}.</p>', app.banners)


def toggle(path, g):
    """Links to the male and female text of the same page."""
    def one(code, label):
        on = ' class="on"' if g == code else ""
        return f'<a{on} href="{e(path)}?g={code}">{label}</a>'
    return f'<p class="filters muted">Text shown for: {one("m", "male")} {one("f", "female")}</p>'


def lore_page(app, query):
    if not built(app):
        return no_build(app, "Lore")
    g = gender(query)
    heroes = docs(app, "hero")
    stories = sum(len(d) for _, _, _, d in heroes)
    with_stories = sum(1 for _, _, _, d in heroes if d)
    groups, texts = docs(app, "group"), docs(app, "text")
    pages_n = sum(len(d["pages"]) for _, _, _, d in texts)
    items = docs(app, "item")
    cases = docs(app, "case")
    # what only closed pages show is not named or counted for visitors
    hero_row = "" if public(app) else (
        f'<tr><td>Hero stories</td><td class="n">{stories}</td><td>{with_stories} of {len(heroes)} heroes have '
        'stories (shown on <a href="/heroes">the hero pages</a>)</td></tr>')
    unlisted_row = "" if public(app) else (
        f'<tr><td><a href="/lore/unlisted?g={g}">Not yet listed in the game</a></td>'
        f'<td class="n">{unlisted_count(app)}</td><td>conversations in the game files that the client\'s dialogue '
        'index does not list</td></tr>')
    rows = (f'{hero_row}<tr><td><a href="/lore/story?g={g}">Story</a></td><td class="n">{len(docs(app, "line"))}</td>'
            f'<td>story lines in {len(docs(app, "chapter"))} chapters</td></tr>'
            f'<tr><td><a href="/lore/archive?g={g}">Archive</a></td><td class="n">{len(texts)}</td><td>texts in '
            f'{len(groups)} groups, {pages_n} pages</td></tr>'
            f'<tr><td>Item stories</td><td class="n">{sum(1 for _, _, _, d in items if d["has_row"])}</td>'
            f'<td>of {len(items)} gallery items</td></tr>'
            f'<tr><td><a href="/lore/cases?g={g}">Investigation log</a></td><td class="n">{len(cases)}</td>'
            f'<td>cases</td></tr>{unlisted_row}')
    body = (toggle("/lore", g) + '<table><tr><th>Part</th><th class="n">Stored</th><th>Note</th></tr>'
            f'{rows}</table>')
    return layout("Lore", body, app.banners)


def _zone(doc):
    return doc["zone"], doc.get("zone_name")


def archive_page(app, query):
    if not built(app):
        return no_build(app, "Archive")
    g = gender(query)
    groups = docs(app, "group")
    by_zone = {}
    for gid, _, _, d in groups:
        by_zone.setdefault(d["zone"], []).append((gid, d))
    out = []
    for zone, items in sorted(by_zone.items(), key=lambda kv: min(d["order"] if isinstance(d["order"], (int, float)) else 0
                                                                 for _, d in kv[1])):
        name = items[0][1].get("zone_name")
        out.append(f'<h2>{show(app, name, g, "zone " + str(int(zone))) if name else e("zone " + str(int(zone)))}</h2>'
                   '<table><tr><th>Group</th><th class="n">Texts</th><th class="n">Pages</th>'
                   '<th class="n">Item stories</th></tr>')
        for gid, d in items:
            texts = docs(app, "text", gid)
            its = docs(app, "item", gid)
            out.append(f'<tr><td><a href="/lore/archive/{e(quote(gid, safe=""))}?g={g}">{show(app, d["name"], g, gid)}</a></td>'
                       f'<td class="n">{len(texts)}</td><td class="n">{sum(len(t["pages"]) for _, _, _, t in texts)}</td>'
                       f'<td class="n">{sum(1 for _, _, _, i in its if i["has_row"])}</td></tr>')
        out.append("</table>")
    body = toggle("/lore/archive", g) + "".join(out)
    return layout("Archive", body, app.banners)


def group_page(app, key, query):
    """The page of one gallery group, or None when there is none."""
    row = app.db.execute("SELECT json FROM lore_docs WHERE kind='group' AND id=?", (key,)).fetchone()
    if row is None:
        return None
    g = gender(query)
    d = json.loads(row[0])
    out = []
    for tid, _, _, t in docs(app, "text", key):
        out.append(f'<h2>Text {e(tid)}</h2>')
        if not t["pages"]:
            out.append('<p class="muted">no pages in the cache</p>')
        for p in t["pages"]:
            out.append(f'<div class="apage"><h3>{show(app, p["title"], g, "no title")}</h3>'
                       f'<p>{show(app, p["content"], g)}</p></div>')
    items = docs(app, "item", key)
    if items:
        out.append("<h2>Item stories</h2>")
        for iid, _, _, i in items:
            if not i["has_row"]:
                out.append(f'<div class="aitem"><h3>Item {e(iid)}</h3><p class="muted">no story row in the cache</p></div>')
            else:
                out.append(f'<div class="aitem"><h3>Item {e(iid)}</h3><p>{show(app, i["content"], g)}</p></div>')
    if not out:
        out.append('<p class="muted">no texts or item stories in this group</p>')
    body = (f'<p><a href="/lore/archive?g={g}">All groups</a></p>' + toggle(f"/lore/archive/{quote(key, safe='')}", g)
            + "".join(out))
    return layout(f"Archive: {key}" if not is_shown(d["name"]) else
                  "Archive: " + picked(d["name"], g), body, app.banners)


def cases_page(app, query):
    if not built(app):
        return no_build(app, "Investigation log")
    g = gender(query)
    rows = "".join(f'<tr><td>{show(app, c["name"], g, "case " + cid)}</td><td>{show(app, c["text"], g)}</td></tr>'
                   for cid, _, _, c in docs(app, "case"))
    body = toggle("/lore/cases", g) + (f'<table class="cases"><tr><th>Case</th><th>Text</th></tr>{rows}</table>' if rows
                                       else '<p class="muted">no cases in the cache</p>')
    return layout("Investigation log", body, app.banners)


def unlock_text(story):
    """The client's unlock rule for one story as a phrase."""
    if story.get("default"):
        return "open from the start"
    trust = int(story.get("trust") or 0)
    return f"opens at trust {trust}" + ("" if trust else " (no reward row names it)")


def stories_section(app, hero_id, query):
    """The "Stories" section of `/hero/<id>`."""
    if not built(app):
        return f'<h2>Stories</h2><p class="muted">no lore in the cache: {e(BUILD_LORE)}.</p>'
    row = app.db.execute("SELECT json FROM lore_docs WHERE kind='hero' AND id=?", (str(int(hero_id)),)).fetchone()
    stories = json.loads(row[0]) if row else []
    if not stories:
        return '<h2>Stories</h2><p class="muted">no stories in the cache</p>'
    g = gender(query)
    other = "m" if g == "f" else "f"
    pairs = [(k, v) for k, vs in sorted(query.items()) if k != "g" for v in vs] + [("g", other)]
    link = e(f"/hero/{int(hero_id)}?{urlencode(pairs)}")
    out = [f'<h2>Stories</h2><p class="muted">{len(stories)} stories, in the client\'s order. '
           f'<a href="{link}">Show the {"female" if other == "f" else "male"} text</a>.</p>']
    for i, s in enumerate(stories, 1):
        out.append(f'<div class="story"><h3>Story {i} <span class="muted">({e(unlock_text(s))})</span></h3>'
                   f'<p>{show(app, s["story"], g)}</p></div>')
    return "".join(out)


# ---- the story pages (WEB-4 step 9): chapters, story lines, plots ----------------------------------------------------

LINE_TYPES = {1: "Main", 2: "Branch"}  # READ IN CODE hu_game_common2.lua 75246-75541 (the task history lists these two)
ORDER_NOTE = ("Dialogue is in line-id order. A choice is placed after the row whose choice id names it. The game's own "
              "order comes from its dialogue tree, which the cache does not hold, so this order is a reading of the ids.")


def label(app, t, g, word, ident):
    """HTML of a name: the stored text when it is shown, else `<word> <id>` (an untranslated or empty name is no text)."""
    return show(app, t, g, f"{word} {ident}") if is_shown(t) else e(f"{word} {ident}")


def speaker_html(app, row, plot, g):
    sp = row["speaker"]
    if not sp or sp.get("status") == "empty" or (sp.get("status") in SHOWN and not sp.get("en")):
        return ""
    if sp.get("status") not in SHOWN:
        return f'<span class="speaker muted">{e("speaker " + str(plot * 100 + row["n"]))}</span> '
    return f'<b class="speaker">{show(app, sp, g)}</b> '


def present(t):
    """True when a stored text exists in the cache: any status but `empty`. A miss or a placeholder is present (the page
    shows the not-translated note for it); an empty text, or a shown one with no English, is not."""
    return bool(t) and t.get("status") != "empty" and not (t.get("status") in SHOWN and not t.get("en"))


def dialogue_html(app, plot, row, g):
    """One dialogue row. `data-row` is its id and `data-status` its stored status, for the check."""
    rid = plot * 100 + row["n"]
    return (f'<p class="dline" data-row="{rid}" data-status="{e(row["text"].get("status", ""))}">'
            f'{speaker_html(app, row, plot, g)}{show(app, row["text"], g, "no text")}</p>')


BRANCH_NOTE = ("The options of a choice are alternatives: each shows its own branch rows, and a branch row is not repeated "
               "in the rows above or below.")


def plot_html(app, plot, step_plot, g):
    """One plot: its summary heading, the skip text, the step's outline (above the dialogue, when the plot has both),
    then its dialogue rows in id order. A choice follows the row that names it; the rows of an option's branch (the
    statements that are rows of this plot) are shown under that option only and left out of the main list."""
    row = app.db.execute("SELECT json FROM lore_plots WHERE plot=?", (plot,)).fetchone()
    doc = json.loads(row[0]) if row else {"lines": [], "choices": {}, "skip": None}
    return plot_doc_html(app, plot, doc, step_plot, g, link=bool(row and step_plot))


def plot_doc_html(app, plot, doc, step_plot, g, heading_note=None, link=False):
    """`plot_html` for a stored plot document `doc` ({"lines", "choices", "skip"}); `heading_note` (plain text) ends the
    heading. `link`: the heading has a link to the plot's own page, which nothing else links when a story step lists the plot."""
    des = step_plot.get("des") if step_plot else None
    outline = step_plot.get("outline") if step_plot else None
    out = [f'<div class="plot"><h4>Plot {plot}'
           + (f' <span class="muted">{show(app, des, g)}</span>' if present(des) else "")
           + (f' <span class="muted">{e(heading_note)}</span>' if heading_note else "")
           + (f' <a href="/lore/plot/{plot}?g={g}">own page</a>' if link else "") + "</h4>"]
    if present(outline):
        out.append(f'<p class="summary">{show(app, outline, g)}</p>')
    if present(doc.get("skip")):
        out.append(f'<p class="skip muted">Skip text: {show(app, doc["skip"], g)}</p>')
    if not doc["lines"] and not present(outline):
        out.append('<p class="muted">no dialogue and no summary in the cache</p>')
    by_n = {r["n"]: r for r in doc["lines"]}
    shown_choices = {str(r["choice"]) for r in doc["lines"] if r["choice"] and doc["choices"].get(str(r["choice"]))}
    branch = {s % 100 for c in shown_choices for o in doc["choices"][c] for s in o["statements"]
              if s // 100 == plot and s % 100 in by_n}
    if shown_choices:
        out.append(f'<p class="muted">{e(BRANCH_NOTE)}</p>')
    done = set()

    def block(r, stack):
        """The row, then the options of the choice it names; each option holds its branch rows (which may name
        choices of their own). `stack` guards a branch that leads back to a row above it."""
        done.add(r["n"])
        out.append(dialogue_html(app, plot, r, g))
        options = doc["choices"].get(str(r["choice"])) if r["choice"] else None
        if not options:
            return
        out.append('<ol class="choice">')
        for o in options:
            out.append("<li>" + ("(no text)" if o["empty"] else show(app, o["text"], g, "no text")))
            # a statement id is a dialogue row id; only the rows of this plot are on hand
            mine = [by_n[s % 100] for s in o["statements"] if s // 100 == plot and s % 100 in by_n]
            if o["statements"] and not mine:
                out.append('<p class="muted">branch not in this plot</p>')
            for m in mine:
                if m["n"] in stack or m["n"] == r["n"]:
                    out.append(f'<p class="muted">branch returns to row {plot * 100 + m["n"]}</p>')
                else:
                    block(m, stack | {r["n"]})
            out.append("</li>")
        out.append("</ol>")

    for r in doc["lines"]:
        if r["n"] not in branch:
            block(r, frozenset())
    for r in doc["lines"]:  # a branch that no row above reaches (a loop of branches) is still shown
        if r["n"] not in done:
            block(r, frozenset())
    out.append("</div>")
    return "".join(out)


def story_page(app, query):
    if not built(app):
        return no_build(app, "Story")
    g = gender(query)
    count = {}
    for _, parent, _, d in docs(app, "line"):
        n = count.setdefault(parent, [0, 0])
        n[0] += 1
        n[1] += is_shown(d["name"])
    rows = []
    for cid, _, _, c in docs(app, "chapter"):
        n = count.get(cid, [0, 0])
        rows.append(f'<tr><td><a href="/lore/chapter/{e(cid)}?g={g}">{label(app, c["name"], g, "chapter", cid)}</a></td>'
                    f'<td class="n">{n[0]}</td><td class="n">{n[1]}</td></tr>')
    total = sum(n[0] for n in count.values())
    body = (toggle("/lore/story", g) + f'<p class="muted">{len(rows)} chapters, {total} story lines.</p>'
            '<table><tr><th>Chapter</th><th class="n">Lines</th><th class="n">Named</th></tr>' + "".join(rows) + "</table>")
    groups = talk_groups(app)
    if groups:
        trs = "".join(f'<tr><td><a href="/lore/talk/{ch}/{quote(k, safe="")}?g={g}">{e(_talk_title(ch, k))}</a></td>'
                      f'<td class="n">{len(v)}</td></tr>' for (ch, k), v in sorted(groups.items()))
        body += ("<h2>Other conversations</h2>"
                 f'<p class="muted">{sum(len(v) for v in groups.values())} plots that no story step lists.</p>'
                 f'<table><tr><th>Group</th><th class="n">Plots</th></tr>{trs}</table>')
    if not public(app):
        body += (f'<p class="muted">Dialogue that is in the game files but not in the client\'s dialogue index: '
                 f'<a href="/lore/unlisted?g={g}">not yet listed in the game</a>.</p>')
    return layout("Story", body, app.banners)


def chapter_page(app, cid, query):
    """The page of one chapter, or None when there is none."""
    row = app.db.execute("SELECT json FROM lore_docs WHERE kind='chapter' AND id=?", (str(cid),)).fetchone()
    if row is None:
        return None
    g = gender(query)
    c = json.loads(row[0])
    lines = docs(app, "line", str(cid))
    by_type = {}
    for lid, _, _, d in lines:
        by_type.setdefault(d["type"], []).append((lid, d))
    out = []
    for ltype in sorted(by_type):
        items = sorted(by_type[ltype], key=lambda x: not is_shown(x[1]["name"]))  # named first, ids keep their order
        out.append(f'<h2>{e(LINE_TYPES.get(ltype, f"type {ltype}"))} lines</h2><ul>')
        for lid, d in items:
            out.append(f'<li><a href="/lore/line/{e(lid)}?g={g}">{label(app, d["name"], g, "line", lid)}</a> '
                       f'<span class="muted">({len(d["steps"])} steps)</span></li>')
        out.append("</ul>")
    if not lines:
        out.append('<p class="muted">no story lines in this chapter</p>')
    head = "".join(f'<p>{show(app, c[k], g)}</p>' for k in ("text", "tip") if present(c[k]))
    body = ('<p><a href="/lore/story?g=%s">All chapters</a></p>' % g + toggle(f"/lore/chapter/{cid}", g) + head
            + f'<p class="muted">{len(lines)} story lines.</p>' + "".join(out))
    return layout(f"Chapter {cid}", body, app.banners)


def line_page(app, lid, query):
    """The page of one story line (its steps, their story text and plots), or None when there is none."""
    row = app.db.execute("SELECT parent, json FROM lore_docs WHERE kind='line' AND id=?", (str(lid),)).fetchone()
    if row is None:
        return None
    g = gender(query)
    d = json.loads(row[1])
    out = []
    for s in d["steps"]:
        out.append(f'<div class="step"><h3>Step {s["task"]}.{s["step"]}</h3>')
        for k in ("story", "detail"):
            if present(s[k]):
                out.append(f"<p>{show(app, s[k], g)}</p>")
        if not s["plots"] and not present(s["story"]) and not present(s["detail"]):
            out.append('<p class="muted">no text in the cache</p>')
        out.extend(plot_html(app, p["id"], p, g) for p in s["plots"])
        out.append("</div>")
    if not d["steps"]:
        out.append('<p class="muted">no steps in the cache</p>')
    title = label(app, d["name"], g, "line", lid)
    body = (f'<p><a href="/lore/chapter/{e(row[0])}?g={g}">Chapter {e(row[0])}</a></p>' + toggle(f"/lore/line/{lid}", g)
            + f'<h2>{title}</h2><p class="muted">{e(ORDER_NOTE)}</p>' + "".join(out))
    return layout(f"Line {lid}", body, app.banners)


# ---- the other conversations (WEB-4 step 10): plots no step lists --------------------------------------------------

PER_PAGE = 50
NO_KIND = "-"  # the path segment of a plot whose stored kind is empty
NO_CHAPTER = 0  # a plot gets its chapter from the first story line that lists it, so a plot no step lists has none


def listed_plots(app):
    """{plot id: [line ids that list it]}, from the stored line documents. Read once for a hosted copy (WEB-15): its cache
    does not change, and it has a page per plot."""
    out = getattr(app, "listed_plots_cache", None)
    if out is not None:
        return out
    out = {}
    for lid, _, _, d in docs(app, "line"):
        for s in d["steps"]:
            for p in s["plots"]:
                if lid not in out.setdefault(p["id"], []):
                    out[p["id"]].append(lid)
    if hosted(app):
        app.listed_plots_cache = out
    return out


def talk_groups(app):
    """{(chapter, kind segment): [plot ids in id order]} of the stored plots that no step lists. A plot with no stored
    chapter is under chapter 0 ("no chapter")."""
    listed = listed_plots(app)
    out = {}
    for pid, ch, kind in app.db.execute("SELECT plot, chapter, kind FROM lore_plots ORDER BY plot"):
        if pid not in listed:
            out.setdefault((ch or NO_CHAPTER, kind or NO_KIND), []).append(pid)
    return out


def _talk_title(chapter, kind):
    return ("chapter unknown (no step lists these)" if chapter == NO_CHAPTER else f"chapter {chapter}") + ", " + ("no kind" if kind == NO_KIND else kind)


def parse_page(query):
    """The page number of `?page=N`: 1 when absent, None when it is not a whole number of 1 or more."""
    got = query.get("page")
    if not got:
        return 1
    v = got[0]
    return int(v) if re.fullmatch(r"[0-9]{1,9}", v) and int(v) >= 1 else None


def talk_page(app, chapter, kind, query):
    """The page of the plots no step lists, for a chapter (0: none) and a kind (`-`: none); 50 a page in id order. None
    (404) for a (chapter, kind) pair that holds no such plots, and for a page number that is not a whole number from 1
    to the last page."""
    if not built(app):
        return no_build(app, "Conversations")
    page = parse_page(query)
    if page is None:
        return None
    ids = talk_groups(app).get((chapter, kind))
    if not ids:
        return None
    last = -(-len(ids) // PER_PAGE)
    if page > last:
        return None
    g = gender(query)
    here = f"/lore/talk/{chapter}/{quote(kind, safe='')}"
    out = [f'<p class="muted">{len(ids)} plots that no story step lists, in plot-id order; page {page} of {last}. '
           f'{e(ORDER_NOTE)}</p>']
    for pid in ids[(page - 1) * PER_PAGE: page * PER_PAGE]:
        out.append(f'<p><a href="/lore/plot/{pid}?g={g}">Plot {pid}</a></p>' + plot_html(app, pid, None, g))
    nums = sorted({1, last} | set(range(max(1, page - 3), min(last, page + 3) + 1)))
    nav, prev = [], 0
    for n in nums:
        if n - prev > 1:
            nav.append("&hellip;")
        nav.append(f"<b>{n}</b>" if n == page else f'<a href="{here}?page={n}&amp;g={g}">{n}</a>')
        prev = n
    body = (f'<p><a href="/lore/story?g={g}">Story</a></p>'
            + f'<p class="filters muted">Text shown for: <a href="{here}?page={page}&amp;g=m">male</a> '
              f'<a href="{here}?page={page}&amp;g=f">female</a></p>'
            + "".join(out) + (f'<p class="pages">Pages: {" ".join(nav)}</p>' if last > 1 else ""))
    return layout("Conversations: " + _talk_title(chapter, kind), body, app.banners)


def plot_page(app, pid, query):
    """The page of one stored plot, or None when it is not stored."""
    row = app.db.execute("SELECT chapter, kind FROM lore_plots WHERE plot=?", (pid,)).fetchone()
    if row is None:
        return None
    g = gender(query)
    lines = listed_plots(app).get(pid, [])
    where = ("listed by " + ", ".join(f'<a href="/lore/line/{e(l)}?g={g}">line {e(l)}</a>' for l in lines) if lines
             else f'no story step lists it: <a href="/lore/talk/{row[0] or NO_CHAPTER}/{quote(row[1] or NO_KIND, safe="")}'
                  f'?g={g}">its conversations</a>')
    body = (f'<p><a href="/lore/story?g={g}">Story</a></p>' + toggle(f"/lore/plot/{pid}", g)
            + f'<p class="muted">{where}. {e(ORDER_NOTE)}</p>' + plot_html(app, pid, None, g))
    return layout(f"Plot {pid}", body, app.banners)


# ---- the dialogue outside the index (WEB-7) ------------------------------------------------------------------------

UNLISTED_TITLE = "Not yet listed in the game"
UNLISTED_NOTE = "(not yet listed in the game)"
BUILD_UNLISTED_NOTE = f"The cache has no rows for the dialogue outside the index: {BUILD_LORE}."


def unlisted_summary(app):
    """The stored `unlisted_summary` document, or None when the lore part was built without it."""
    row = app.db.execute("SELECT json FROM lore_docs WHERE kind='unlisted_summary' AND id='summary'").fetchone()
    return json.loads(row[0]) if row else None


def unlisted_count(app):
    """The number of stored plots outside the index, or "not built" without the summary row."""
    sm = unlisted_summary(app)
    return "not built" if sm is None else int(sm["plots"])


def unlisted_ids(app):
    return [r[0] for r in app.db.execute("SELECT id FROM lore_docs WHERE kind='unlisted' ORDER BY ord, id")]


def _unlisted_intro(sm):
    files = sm.get("files", [])
    pack = sm.get("pack_season")
    where = "; ".join(
        f"file {f['stem']}: " + (f"a chapter row with the same number is of season {int(f['season'])}" if f.get("season") is not None
                                 else "no chapter row with the same number")
        for f in files)
    return (f'<p>{int(sm["rows"])} dialogue rows in {int(sm["plots"])} conversations, held by {len(files)} config '
            f'file{"" if len(files) == 1 else "s"}, are in the game files but not in the client\'s dialogue index. The '
            f'client reads a dialogue row only through its index, so it cannot show these. {e(where)}'
            + (f"; the pack's latest stage season is {int(pack)}" if pack is not None else "")
            + '. That this is an unreleased season is ASSUMED.</p>'
            + (f'<p class="muted">{int(sm["choices_missing"])} choice ids that these rows name are in no config file and not in '
               f'the index, so the options of those rows are not shown.</p>' if sm.get("choices_missing") else "")
            + f'<p class="muted">{int(sm["english"])} rows have English text, {int(sm["plain"])} are plain text, '
            f'{int(sm["not_translated"])} are not translated in the language table.</p>')


def unlisted_page(app, query):
    """`/lore/unlisted?page=N`: the plots outside the index, 50 a page. None (404) for a page that is not a whole number
    from 1 to the last page. A cache without the summary row names the build."""
    sm = unlisted_summary(app)
    if sm is None:
        return layout(UNLISTED_TITLE, f'<p class="muted">{e(BUILD_UNLISTED_NOTE)}</p>', app.banners)
    page = parse_page(query)
    ids = unlisted_ids(app)
    last = max(1, -(-len(ids) // PER_PAGE))
    if page is None or page > last:
        return None
    g = gender(query)
    here = "/lore/unlisted"
    if not ids:
        return layout(UNLISTED_TITLE, '<p class="muted">this pack has no dialogue outside the index</p>', app.banners)
    out = []
    for pid in ids[(page - 1) * PER_PAGE: page * PER_PAGE]:
        out.append(f'<p><a href="/lore/unlisted/{int(pid)}?g={g}">Plot {int(pid)}</a></p>' + _unlisted_plot(app, int(pid), g))
    nums = sorted({1, last} | set(range(max(1, page - 3), min(last, page + 3) + 1)))
    nav, prev = [], 0
    for n in nums:
        if n - prev > 1:
            nav.append("&hellip;")
        nav.append(f"<b>{n}</b>" if n == page else f'<a href="{here}?page={n}&amp;g={g}">{n}</a>')
        prev = n
    body = (_unlisted_intro(sm) + f'<p class="muted">page {page} of {last}. {e(ORDER_NOTE)}</p>'
            + f'<p class="filters muted">Text shown for: <a href="{here}?page={page}&amp;g=m">male</a> '
              f'<a href="{here}?page={page}&amp;g=f">female</a></p>'
            + "".join(out) + (f'<p class="pages">Pages: {" ".join(nav)}</p>' if last > 1 else ""))
    return layout(UNLISTED_TITLE, body, app.banners)


def _unlisted_plot(app, pid, g):
    row = app.db.execute("SELECT json FROM lore_docs WHERE kind='unlisted' AND id=?", (str(pid),)).fetchone()
    doc = json.loads(row[0])
    html = plot_doc_html(app, pid, doc, None, g, UNLISTED_NOTE)
    if app.db.execute("SELECT 1 FROM lore_plots WHERE plot=?", (pid,)).fetchone():
        html += (f'<p class="muted">The other rows of this plot are in the index: '
                 f'<a href="/lore/plot/{pid}?g={g}">Plot {pid}</a>.</p>')
    return html


def unlisted_plot_page(app, pid, query):
    """`/lore/unlisted/<plot>`, or None when the plot is not stored as outside the index."""
    sm = unlisted_summary(app)
    if sm is None or str(pid) not in set(unlisted_ids(app)):
        return None
    g = gender(query)
    body = (f'<p><a href="/lore/unlisted?g={g}">All plots outside the index</a></p>' + toggle(f"/lore/unlisted/{pid}", g)
            + _unlisted_plot(app, pid, g))
    return layout(f"{UNLISTED_TITLE}: plot {pid}", body, app.banners)
