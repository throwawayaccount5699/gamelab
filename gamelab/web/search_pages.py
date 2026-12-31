"""`/search` (WEB-5 step 4) as plain data, drawn by webui/src/pages/Search.jsx: the results of `gamelab.web.search.find`, read from the cache only.

Why: the index holds the site's English text (gamelab/web/search.py); this page lets a reader find a word in it. It is
GET only and reads only `site.db` through the shared connection, so the route runs under
`app.lock` like every page (about 13 ms typical on the real index; the worst case is `t a s i w h o m` on the last page of `kind=dialogue`,
849 ms, MEASURED 3 runs; repeated terms are dropped before the query). Rules (ours): the query, a title and a
snippet are sent as text and the marks of a snippet as facts, so a stored `<` or `&` never becomes markup. Without `kind` the page shows the number of hits of each kind and the best 5 of
each; with `kind` it pages 50 at a time. A page number that is no whole number
from 1 to the last page is a 404.
A cache with no index, or a file older than version 7, shows how to build it.
"""
import re

from gamelab.web import art, hero_pages, lore_pages, search
from gamelab.web.pages import hosted

BUILD = ".venv/bin/python -m tools.web build --part search"
TOP = 5
LABELS = {"hero": "Heroes", "skill": "Skills", "glossary": "Glossary", "stat": "Attributes", "guide": "Guide and synergy",
          "chapter": "Chapters", "line": "Story lines", "story": "Hero stories", "archive": "Archive and cases",
          "dialogue": "Dialogue", "unlisted": "Dialogue not yet listed in the game", "stage": "Stages and stage lines"}
STALE = "The site's texts have changed since the search was built, so it may miss some or show old ones."
STALE_VERSION = "The search was built by another version of the site, so some links may lead to the wrong place."


def marked(snippet):
    """The pieces of a snippet, each with `mark`: whether it stood between the two marker characters."""
    out = []
    for i, piece in enumerate(re.split(f"[{search.MARK_OPEN}{search.MARK_CLOSE}]", snippet)):
        if piece:
            out.append({"text": piece, "mark": i % 2 == 1})
    return out


def variant_note(url):
    if re.search(r"[?&]g=f(#|$)", url):
        return " (female text)"
    if re.search(r"[?&]text=mn(#|$)", url):
        return " (text outside the season)"
    return ""


def link(q, kind=None, page=None):
    return hero_pages.address("/search", {"q": q, "kind": kind, "page": page if page and page > 1 else None})


def result(app, row):
    _kind, url, title, snippet = row
    hero = re.match(r"/hero/(\d+)", url)
    return {"href": url, "title": title, "face": hero and art.of(app, "unit", int(hero[1])), "note": variant_note(url).strip() or None, "text": marked(snippet)}


def stale(db):
    """True when the index is not from this code and this cache (`search.stale_why`)."""
    return search.stale_why(db) is not None


def counted(n, kind=None):
    return f"{n:,} result{'' if n == 1 else 's'}" + (f" in {LABELS[kind]}" if kind else "")


def search_doc(app, query):
    """The document of `/search`, or None (404) for a page number that is no whole number from 1 to the last page. On a hosted copy (WEB-15) it is the form and an
    empty list, which static/search.js fills with the titles that hold every word of `?q=`, from `/search/titles.json` (gamelab/web/export.py)."""
    props = {"titles": bool(hosted(app)), "longest": search.MAX_QUERY, "q": "", "kind": None, "says": None, "notes": [], "command": None, "kinds": [],
             "groups": [], "rows": [], "pager": None}

    def doc(title="Search", banners=None, **more):
        return {"page": "Search", "title": title, "banners": app.banners if banners is None else banners, "props": props | more}
    if hosted(app):
        return doc()
    q, page, kind = hero_pages.first(query, "q"), lore_pages.parse_page(query), hero_pages.first(query, "kind")
    if page is None:
        return None
    kind = kind if kind in search.KINDS else None
    props.update(q=q, kind=kind)
    if not q.strip():
        return doc()
    got = (search.find(app.db, q, kind=kind, page=page, per=search.PER_PAGE) if kind
           else search.find_top(app.db, q, TOP))
    state = got["state"]
    if state == "not_built":
        return doc(says="The site's text has not been made searchable yet.", command=BUILD)
    why = search.stale_why(app.db)
    banners = [*app.banners, *([STALE if why == "source" else STALE_VERSION] if why else [])]
    props["notes"] = [f"{n[0].upper()}{n[1:]}." for n in got["notes"]]
    if state != "ok":
        return doc(banners=banners, says="Nothing to search for: there is no letter or digit in it." if state == "empty" else f"The search failed ({got['message']}).")
    counts = got["counts"]
    every, total = sum(counts.values()), got["total"]
    kinds = [{"label": "All kinds", "on": kind is None, "count": f"{every:,}", "href": link(q)}] + [
        {"label": LABELS[k], "on": k == kind, "count": f"{counts.get(k, 0):,}", "href": link(q, k) if counts.get(k) else None}
        for k in search.KINDS if counts.get(k) or k == kind]
    if page > 1 and (kind is None or not total):
        return None
    if not total:
        return doc(f"Search: {q}", banners, says=f"No results for {q}." if not every else f"No result in {LABELS[kind]} for {q}. {counted(every)} in other kinds.",
                   kinds=kinds if every else [])
    says = f"{counted(total, kind)} for {q}."
    if kind is None:
        return doc(f"Search: {q}", banners, says=says, kinds=kinds, groups=[{
            "name": LABELS[k], "count": f"{counts[k]:,}", "href": link(q, k) if counts[k] > TOP else None, "rows": [result(app, r) for r in got["groups"].get(k, [])]}
            for k in search.KINDS if counts.get(k)])
    last = -(-total // search.PER_PAGE)
    if page > last:
        return None
    return doc(f"Search: {q}" + (f", page {page}" if page > 1 else ""), banners, says=says, kinds=kinds, rows=[result(app, r) for r in got["rows"]],
               pager=hero_pages.pager(page, last, lambda n: link(q, kind, n)))
