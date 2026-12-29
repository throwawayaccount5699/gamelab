"""HTML of `/search` (WEB-5 step 4): the results of `gamelab.web.search.find`, read from the cache only.

Why: the index holds the site's English text (gamelab/web/search.py); this page lets a reader find a word in it. It is
server-rendered with no script, GET only, and reads only `site.db` through the shared connection, so the route runs under
`app.lock` like every page (about 13 ms typical on the real index; the worst case is `t a s i w h o m` on the last page of `kind=dialogue`,
849 ms, MEASURED 3 runs; repeated terms are dropped before the query). Rules (ours): the query, every title and every
snippet are `html.escape`d first, and only then do the two snippet marker characters become `<mark>` and `</mark>`, so a
stored `<` or `&` never becomes markup. Without `kind` the page shows the number of hits of each kind and the best 5 of
each; with `kind` it pages 50 at a time. A page number that is not a whole number from 1 to the last page is a 404.
A cache with no index, or a file older than version 7, shows how to build it.
"""
import re
from urllib.parse import urlencode

from gamelab.web import hero_pages, lore_pages, search
from gamelab.web.pages import e, hosted, layout

BUILD = ".venv/bin/python -m tools.web build --part search"
TOP = 5
LABELS = {"hero": "Heroes", "skill": "Skills", "glossary": "Glossary", "stat": "Attributes", "guide": "Guide and synergy",
          "chapter": "Chapters", "line": "Story lines", "story": "Hero stories", "archive": "Archive and cases",
          "dialogue": "Dialogue", "unlisted": "Dialogue not yet listed in the game", "stage": "Stages and stage lines"}
STALE = "The search index is older than the cache (the cache was built again since): run `%s`." % BUILD
STALE_VERSION = "The search index was made by another version of the indexer: run `%s`." % BUILD
FORM_HINT = "Type part of a word; every word must be in the text. Case and accents do not matter."


def marked(snippet):
    """Snippet text as HTML: escaped first, then the two marker characters become `<mark>` and `</mark>`."""
    return e(snippet).replace(search.MARK_OPEN, "<mark>").replace(search.MARK_CLOSE, "</mark>")


def variant_note(url):
    if re.search(r"[?&]g=f$", url):
        return " (female text)"
    if re.search(r"[?&]text=mn$", url):
        return " (text outside the season)"
    return ""


def form(q="", kind=None):
    hidden = f'<input type="hidden" name="kind" value="{e(kind)}">' if kind in search.KINDS else ""
    return (f'<form method="get" action="/search" role="search"><label>Search the site\'s text '
            f'<input type="search" name="q" value="{e(q)}" size="40" maxlength="{search.MAX_QUERY}"></label>{hidden} '
            f'<button type="submit">Search</button></form><p class="muted">{e(FORM_HINT)}</p>')


def link(q, kind=None, page=None):
    pairs = [("q", q)] + ([("kind", kind)] if kind else []) + ([("page", page)] if page and page > 1 else [])
    return "/search?" + urlencode(pairs)


def result_item(row):
    kind, url, title, snippet = row
    return (f'<li><a href="{e(url)}">{e(title)}</a><span class="muted">{e(variant_note(url))}</span>'
            f'<div class="snip">{marked(snippet)}</div></li>')


def stale(db):
    """True when the index is not from this code and this cache (`search.stale_why`)."""
    return search.stale_why(db) is not None


def titles_page(app):
    """`/search` of a hosted copy (WEB-15): the form and an empty list that static/search.js fills with the titles that hold
    every word of `?q=`, from `/search/titles.json` (gamelab/web/export.py). The text inside pages is not searched."""
    return layout("Search", '<form method="get" action="/search" role="search"><label>Search the titles of the pages '
                  f'<input type="search" name="q" id="titles-q" size="40" maxlength="{search.MAX_QUERY}"></label> '
                  '<button type="submit">Search</button></form><p class="muted">Every word must be in the title. The text inside '
                  'the pages is searched only on the Mac\'s site.</p><p id="titles-count" class="muted"></p>'
                  '<ul id="titles" class="results"></ul><script src="/static/search.js" defer></script>', app.banners)


def search_page(app, query):
    """The page, or None (404) for a page number that is not a whole number from 1 to the last page."""
    if hosted(app):
        return titles_page(app)
    q = hero_pages.first(query, "q")
    page = lore_pages.parse_page(query)
    if page is None:
        return None
    kind = hero_pages.first(query, "kind")
    kind = kind if kind in search.KINDS else None
    if not q.strip():
        return layout("Search", form(), app.banners) if page == 1 else None
    got = (search.find(app.db, q, kind=kind, page=page, per=search.PER_PAGE) if kind
           else search.find_top(app.db, q, TOP))
    head = form(q, kind)
    banners = list(app.banners)
    state = got["state"]
    if state == "not_built":
        return layout("Search", head + f'<p>The cache has no search index: run <code>{e(BUILD)}</code>.</p>', banners)
    why = search.stale_why(app.db)
    if why:
        banners.append(STALE if why == "source" else STALE_VERSION)
    notes = "".join(f'<p class="muted">{e(n)}.</p>' for n in got["notes"])
    if state == "empty":
        return layout("Search", head + notes + '<p>Nothing to search for: the query holds no letter or digit.</p>', banners)
    if state == "error":
        return layout("Search", head + notes + f'<p>The search failed ({e(got["message"])}).</p>', banners)
    echo = f'for <b>{e(q)}</b>'
    if not got["total"]:
        return (layout("Search", head + notes + f'<p>No results {echo}.</p>', banners)) if page == 1 else None
    if kind is None:
        if page != 1:
            return None
        out = [f'<p>{got["total"]} results {echo}.</p>']
        for k in search.KINDS:
            n = got["counts"].get(k)
            if not n:
                continue
            rows = got["groups"].get(k, [])
            out.append(f'<h2>{e(LABELS[k])} ({n})</h2><ul class="results">{"".join(result_item(r) for r in rows)}</ul>'
                       + (f'<p><a href="{e(link(q, k))}">all {n}</a></p>' if n > TOP else ""))
        return layout("Search", head + notes + "".join(out), banners)
    last = -(-got["total"] // search.PER_PAGE)
    if page > last:
        return None
    nums = sorted({1, last} | set(range(max(1, page - 3), min(last, page + 3) + 1)))
    nav, prev = [], 0
    for n in nums:
        if n - prev > 1:
            nav.append("&hellip;")
        nav.append(f"<b>{n}</b>" if n == page else f'<a href="{e(link(q, kind, n))}">{n}</a>')
        prev = n
    body = (head + notes + f'<p>{got["total"]} {e(LABELS[kind].lower())} {echo}; page {page} of {last}. '
            f'<a href="{e(link(q))}">All kinds</a></p><ul class="results">{"".join(result_item(r) for r in got["rows"])}</ul>'
            + (f'<p class="pages">Pages: {" ".join(nav)}</p>' if last > 1 else ""))
    return layout("Search", body, banners)
